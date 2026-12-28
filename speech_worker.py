#!/usr/bin/env python3
"""Synapse local speech worker (CPU only). Started on demand by local_qwen_agent.py
with the speech-venv interpreter; exits by itself after SPEECH_IDLE_SEC idle so the
Whisper/Piper models are unloaded from RAM. Protocol: one JSON request per stdin
line, one JSON response per stdout line. Never uses the GPU."""
import base64
import io
import json
import os
import sys
import threading
import time
import wave

os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ.setdefault("HF_HUB_OFFLINE", "1")

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.environ.get("SYNAPSE_SPEECH_MODELS") or os.path.join(HERE, "speech-models")
IDLE = float(os.environ.get("SPEECH_IDLE_SEC") or 300)
WHISPER_NAME = os.environ.get("SYNAPSE_WHISPER_MODEL") or "base.en"
PIPER_NAME = os.environ.get("SYNAPSE_PIPER_VOICE") or "en_US-lessac-medium"

_whisper = None
_piper = None
_last = time.time()
_busy = threading.Lock()


def whisper_dir():
    snaps = os.path.join(MODELS, "models--Systran--faster-whisper-" + WHISPER_NAME, "snapshots")
    if os.path.isdir(snaps):
        for d in sorted(os.listdir(snaps)):
            p = os.path.join(snaps, d)
            if os.path.isfile(os.path.join(p, "model.bin")):
                return p
    p = os.path.join(MODELS, WHISPER_NAME)
    return p if os.path.isfile(os.path.join(p, "model.bin")) else None


def piper_path():
    p = os.path.join(MODELS, PIPER_NAME + ".onnx")
    return p if os.path.isfile(p) and os.path.isfile(p + ".json") else None


def stt_available():
    try:
        import faster_whisper  # noqa: F401
    except Exception:
        return False
    return whisper_dir() is not None


def tts_available():
    try:
        import piper_tts  # noqa: F401
    except Exception:
        try:
            import piper_tts  # noqa: F401
        except Exception:
            return False
    return piper_path() is not None


def do_stt(req):
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        _whisper = WhisperModel(whisper_dir(), device="cpu", compute_type="int8",
                                cpu_threads=max(1, min(8, (os.cpu_count() or 4) // 2)))
    audio = base64.b64decode(req.get("audio") or "")
    if not audio:
        return {"ok": False, "error": "empty audio"}
    segments, info = _whisper.transcribe(io.BytesIO(audio), language=req.get("lang") or "en",
                                         beam_size=5, vad_filter=True)
    text = " ".join(s.text.strip() for s in segments).strip()
    return {"ok": True, "text": text, "duration": round(float(getattr(info, "duration", 0) or 0), 2)}


def do_tts(req):
    global _piper
    if _piper is None:
        try:
            from piper import PiperVoice
        except ImportError:
            from piper_tts import PiperVoice
        _piper = PiperVoice.load(piper_path(), use_cuda=False)
    text = str(req.get("text") or "").strip()
    if not text:
        return {"ok": False, "error": "empty text"}
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        _piper.synthesize_wav(text, w)
    return {"ok": True, "wav": base64.b64encode(buf.getvalue()).decode("ascii")}


def idle_watch():
    while True:
        time.sleep(5)
        if time.time() - _last > IDLE and not _busy.locked():
            os._exit(0)


def main():
    global _last
    threading.Thread(target=idle_watch, daemon=True).start()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        _last = time.time()
        try:
            req = json.loads(line)
        except ValueError:
            out.write(json.dumps({"ok": False, "error": "bad request"}) + "\n")
            out.flush()
            continue
        op = req.get("op")
        with _busy:
            try:
                if op == "caps":
                    res = {"ok": True, "stt": stt_available(), "tts": tts_available()}
                elif op == "stt":
                    res = do_stt(req)
                elif op == "tts":
                    res = do_tts(req)
                else:
                    res = {"ok": False, "error": "unknown op"}
            except Exception as e:  # report, keep serving
                res = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
        res["id"] = req.get("id")
        out.write(json.dumps(res, ensure_ascii=False) + "\n")
        out.flush()
        _last = time.time()


if __name__ == "__main__":
    main()
