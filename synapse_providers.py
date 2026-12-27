"""Model provider configuration and adapters for Synapse.

Lets Synapse talk to a local LLM server (Ollama, LM Studio, llama-server) or a
frontier cloud API (xAI, OpenAI, OpenRouter, Anthropic) or any custom
OpenAI-compatible endpoint. Standard library only.

Two configuration styles are supported in config.json:

* Single provider (the default for new users)::

    {"provider": "ollama", "api_base": "http://127.0.0.1:11434/v1", "model": "qwen3:8b"}

* Legacy multi-endpoint failover (kept for existing installs)::

    {"endpoints": [{"name": "model server", "url": "http://127.0.0.1:8080"}], "model": "..."}

  Legacy endpoint URLs are server roots; "/v1/chat/completions" is appended.

Environment fallbacks: SYNAPSE_PROVIDER, SYNAPSE_API_BASE, SYNAPSE_MODEL,
SYNAPSE_API_KEY, plus XAI_API_KEY, OPENAI_API_KEY, OPENROUTER_API_KEY and
ANTHROPIC_API_KEY for the matching provider.

API keys are never logged and never returned by the settings API; only a
masked form (last 4 characters) is exposed.
"""
import json
import os
import urllib.error
import urllib.request

ANTHROPIC_VERSION = "2023-06-01"

PRESETS = {
    "ollama": {"label": "Ollama", "api_base": "http://127.0.0.1:11434/v1", "model": "", "env": "", "kind": "openai", "needs_key": False},
    "lmstudio": {"label": "LM Studio", "api_base": "http://127.0.0.1:1234/v1", "model": "", "env": "", "kind": "openai", "needs_key": False},
    "llama_server": {"label": "llama-server", "api_base": "http://127.0.0.1:8080/v1", "model": "", "env": "", "kind": "openai", "needs_key": False},
    "xai": {"label": "xAI (Grok)", "api_base": "https://api.x.ai/v1", "model": "grok-3-mini", "env": "XAI_API_KEY", "kind": "openai", "needs_key": True},
    "openai": {"label": "OpenAI", "api_base": "https://api.openai.com/v1", "model": "gpt-4o-mini", "env": "OPENAI_API_KEY", "kind": "openai", "needs_key": True},
    "anthropic": {"label": "Anthropic (Claude)", "api_base": "https://api.anthropic.com/v1", "model": "claude-3-5-haiku-latest", "env": "ANTHROPIC_API_KEY", "kind": "anthropic", "needs_key": True},
    "openrouter": {"label": "OpenRouter", "api_base": "https://openrouter.ai/api/v1", "model": "openai/gpt-4o-mini", "env": "OPENROUTER_API_KEY", "kind": "openai", "needs_key": True},
    "custom": {"label": "Custom OpenAI-compatible", "api_base": "", "model": "", "env": "SYNAPSE_API_KEY", "kind": "openai", "needs_key": False},
}
PRESET_ORDER = ["ollama", "lmstudio", "llama_server", "xai", "openai", "anthropic", "openrouter", "custom"]

_ALIASES = {
    "lm studio": "lmstudio", "lm-studio": "lmstudio", "llama-server": "llama_server", "llamaserver": "llama_server",
    "llama.cpp": "llama_server", "grok": "xai", "x.ai": "xai", "claude": "anthropic", "open-router": "openrouter",
    "openai-compatible": "custom", "openai_compatible": "custom",
}

SETTING_KEYS = ("provider", "api_base", "model", "api_key", "temperature", "max_tokens")


def norm_provider(name):
    p = str(name or "").strip().lower()
    p = _ALIASES.get(p, p)
    return p if p in PRESETS else ""


def normalize_api_base(url, provider=""):
    """Return the API base ending in /v1 (or the provider's versioned path).

    Accepts a server root (http://localhost:11434), a versioned base
    (http://localhost:11434/v1) or a full endpoint URL (.../v1/chat/completions).
    """
    u = str(url or "").strip().rstrip("/")
    if not u:
        u = PRESETS.get(norm_provider(provider), {}).get("api_base", "")
    if not u:
        return ""
    low = u.lower()
    for suffix in ("/chat/completions", "/completions", "/messages", "/models"):
        if low.endswith(suffix):
            u = u[: -len(suffix)].rstrip("/")
            low = u.lower()
            break
    if low.endswith("/v1"):
        return u
    # A base that already carries some other version segment (e.g. /v2, /api/v1beta) is left alone.
    tail = low.rsplit("/", 1)[-1]
    if len(tail) >= 2 and tail[0] == "v" and tail[1].isdigit():
        return u
    return u + "/v1"


def _legacy_endpoints(cfg):
    eps = cfg.get("endpoints")
    return [e for e in eps if isinstance(e, dict) and e.get("url")] if isinstance(eps, list) else []


def active_provider(cfg):
    """Provider name in effect, or "" when the legacy endpoints list is used."""
    p = norm_provider(cfg.get("provider"))
    if p:
        return p
    if _legacy_endpoints(cfg):
        return ""
    p = norm_provider(os.environ.get("SYNAPSE_PROVIDER"))
    if p:
        return p
    if cfg.get("api_base") or os.environ.get("SYNAPSE_API_BASE"):
        return "custom"
    return "ollama"   # friendly default for a fresh public install


def resolve_api_key(cfg, provider):
    """(key, source) where source is 'config', 'env' or ''."""
    k = str(cfg.get("api_key") or "").strip()
    if k:
        return k, "config"
    envname = PRESETS.get(provider, {}).get("env", "")
    if envname and os.environ.get(envname, "").strip():
        return os.environ[envname].strip(), "env"
    if os.environ.get("SYNAPSE_API_KEY", "").strip():
        return os.environ["SYNAPSE_API_KEY"].strip(), "env"
    return "", ""


def mask_key(key):
    key = str(key or "")
    if not key:
        return ""
    return ("\u2022\u2022\u2022\u2022" + key[-4:]) if len(key) >= 8 else "\u2022\u2022\u2022\u2022"


def _num(v, default, cast=float, lo=None, hi=None):
    try:
        x = cast(v)
    except (TypeError, ValueError):
        return default
    if lo is not None and x < lo:
        return default
    if hi is not None and x > hi:
        return default
    return x


def resolve(cfg):
    """Effective connection settings for the single-provider mode (None in legacy mode)."""
    p = active_provider(cfg)
    if not p:
        return None
    base = cfg.get("api_base") or os.environ.get("SYNAPSE_API_BASE") or PRESETS[p]["api_base"]
    model = str(cfg.get("model") or os.environ.get("SYNAPSE_MODEL") or PRESETS[p]["model"] or "").strip()
    key, ksrc = resolve_api_key(cfg, p)
    return {
        "provider": p,
        "label": PRESETS[p]["label"],
        "kind": PRESETS[p]["kind"],
        "api_base": normalize_api_base(base, p),
        "model": model,
        "api_key": key,
        "key_source": ksrc,
        "temperature": _num(cfg.get("temperature", 0.3), 0.3, float, 0.0, 2.0),
        "max_tokens": _num(cfg.get("max_tokens", 8192), 8192, int, 1, None),
    }


def model_label(cfg):
    """Short text for the header badge."""
    r = resolve(cfg)
    if r is None:
        return "Legacy endpoints: " + str(cfg.get("model") or "")
    return "%s: %s" % (r["label"], r["model"] or "(choose a model)")


def public_settings(cfg):
    """Settings safe to send to the browser: never includes the raw key."""
    r = resolve(cfg)
    presets = [{"id": k, "label": PRESETS[k]["label"], "api_base": PRESETS[k]["api_base"],
                "model": PRESETS[k]["model"], "needs_key": PRESETS[k]["needs_key"],
                "env": PRESETS[k]["env"]} for k in PRESET_ORDER]
    if r is None:
        key, _ = resolve_api_key(cfg, "")
        return {"mode": "endpoints", "provider": "", "api_base": "", "model": str(cfg.get("model") or ""),
                "temperature": _num(cfg.get("temperature", 0.3), 0.3, float, 0.0, 2.0),
                "max_tokens": _num(cfg.get("max_tokens", 8192), 8192, int, 1, None),
                "has_api_key": bool(key), "api_key_masked": mask_key(key), "key_source": "",
                "endpoints": [{"name": e.get("name", ""), "url": e.get("url", "")} for e in _legacy_endpoints(cfg)],
                "label": model_label(cfg), "presets": presets}
    return {"mode": "provider", "provider": r["provider"], "api_base": r["api_base"], "model": r["model"],
            "temperature": r["temperature"], "max_tokens": r["max_tokens"],
            "has_api_key": bool(r["api_key"]), "api_key_masked": mask_key(r["api_key"]), "key_source": r["key_source"],
            "label": model_label(cfg), "presets": presets}


def apply_settings(disk_cfg, body):
    """Validate a POST /api/settings body and merge provider settings into disk_cfg (modified in place).

    Returns (changed_keys, error). The caller writes disk_cfg and copies changed keys into the live CFG.
    """
    changed = []
    if "provider" in body:
        p = norm_provider(body.get("provider"))
        if not p:
            return [], "unknown provider"
        disk_cfg["provider"] = p
        changed.append("provider")
    if "api_base" in body:
        b = str(body.get("api_base") or "").strip()
        if b and not b.lower().startswith(("http://", "https://")):
            return [], "Base URL must start with http:// or https://"
        disk_cfg["api_base"] = normalize_api_base(b, disk_cfg.get("provider", "")) if b else ""
        changed.append("api_base")
    if "model" in body:
        disk_cfg["model"] = str(body.get("model") or "").strip()
        changed.append("model")
    if body.get("clear_api_key"):
        disk_cfg["api_key"] = ""
        changed.append("api_key")
    elif "api_key" in body:
        k = str(body.get("api_key") or "").strip()
        if k and not k.startswith("\u2022"):
            disk_cfg["api_key"] = k
            changed.append("api_key")
    if "temperature" in body and body.get("temperature") not in (None, ""):
        try:
            t = float(body.get("temperature"))
        except (TypeError, ValueError):
            return [], "temperature must be a number"
        if not 0.0 <= t <= 2.0:
            return [], "temperature must be between 0 and 2"
        disk_cfg["temperature"] = t
        changed.append("temperature")
    if "max_tokens" in body and body.get("max_tokens") not in (None, ""):
        try:
            m = int(body.get("max_tokens"))
        except (TypeError, ValueError):
            return [], "max_tokens must be an integer"
        if m < 1 or m > 1000000:
            return [], "max_tokens must be between 1 and 1000000"
        disk_cfg["max_tokens"] = m
        changed.append("max_tokens")
    return changed, None


def scrub(text, key):
    text = str(text or "")
    if key and len(key) >= 4:
        text = text.replace(key, "[REDACTED]")
    return text


# ---------------------------------------------------------------- Anthropic translation
def _text_of(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for x in content:
            if isinstance(x, dict) and x.get("type") == "text":
                parts.append(str(x.get("text", "")))
            elif isinstance(x, str):
                parts.append(x)
        return "\n".join(parts)
    return str(content)


def _user_blocks(content):
    """OpenAI user content -> Anthropic content blocks (text and image_url data URIs)."""
    if not isinstance(content, list):
        t = _text_of(content)
        return [{"type": "text", "text": t}] if t else []
    blocks = []
    for x in content:
        if isinstance(x, str):
            blocks.append({"type": "text", "text": x})
        elif isinstance(x, dict) and x.get("type") == "text":
            blocks.append({"type": "text", "text": str(x.get("text", ""))})
        elif isinstance(x, dict) and x.get("type") == "image_url":
            url = (x.get("image_url") or {}).get("url", "") if isinstance(x.get("image_url"), dict) else str(x.get("image_url") or "")
            if url.startswith("data:") and ";base64," in url:
                head, data = url.split(";base64,", 1)
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": head[5:] or "image/png", "data": data}})
            elif url:
                blocks.append({"type": "image", "source": {"type": "url", "url": url}})
    return blocks


def openai_to_anthropic(messages, tools=None):
    """Translate OpenAI-format messages/tools to Anthropic (system, messages, tools)."""
    system_parts = []
    out = []

    def push(role, blocks):
        if not blocks:
            return
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": list(blocks)})

    for m in messages or []:
        role = m.get("role")
        if role == "system":
            t = _text_of(m.get("content"))
            if t:
                system_parts.append(t)
        elif role == "user":
            push("user", _user_blocks(m.get("content")))
        elif role == "assistant":
            blocks = []
            t = _text_of(m.get("content"))
            if t:
                blocks.append({"type": "text", "text": t})
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function") or {}
                raw = fn.get("arguments", "{}")
                try:
                    inp = json.loads(raw) if isinstance(raw, str) else (raw or {})
                except ValueError:
                    inp = {}
                if not isinstance(inp, dict):
                    inp = {}
                blocks.append({"type": "tool_use", "id": tc.get("id") or "call_0", "name": fn.get("name", ""), "input": inp})
            push("assistant", blocks)
        elif role == "tool":
            c = m.get("content")
            txt = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
            push("user", [{"type": "tool_result", "tool_use_id": m.get("tool_call_id") or "", "content": txt or ""}])
    if out and out[0]["role"] != "user":
        out.insert(0, {"role": "user", "content": [{"type": "text", "text": "(start)"}]})
    a_tools = []
    for t in tools or []:
        fn = t.get("function") if isinstance(t, dict) and t.get("type", "function") == "function" else t
        if not isinstance(fn, dict) or not fn.get("name"):
            continue
        a_tools.append({"name": fn["name"], "description": fn.get("description", "") or "",
                        "input_schema": fn.get("parameters") or {"type": "object", "properties": {}}})
    return "\n\n".join(system_parts), out, a_tools


def anthropic_to_openai(resp):
    """Translate an Anthropic Messages response into an OpenAI chat-completions shaped dict."""
    texts, calls = [], []
    for b in resp.get("content") or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text":
            texts.append(str(b.get("text", "")))
        elif b.get("type") == "tool_use":
            calls.append({"id": b.get("id") or "", "type": "function",
                          "function": {"name": b.get("name", ""), "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)}})
    msg = {"role": "assistant", "content": "\n".join(t for t in texts if t)}
    if calls:
        msg["tool_calls"] = calls
    stop = resp.get("stop_reason")
    finish = "tool_calls" if calls or stop == "tool_use" else "length" if stop == "max_tokens" else "stop"
    usage = resp.get("usage") or {}
    pt = usage.get("input_tokens")
    ct = usage.get("output_tokens")
    out = {"id": resp.get("id", ""), "object": "chat.completion", "model": resp.get("model", ""),
           "choices": [{"index": 0, "message": msg, "finish_reason": finish}]}
    if isinstance(pt, int):
        out["usage"] = {"prompt_tokens": pt, "completion_tokens": ct if isinstance(ct, int) else 0,
                        "total_tokens": pt + (ct if isinstance(ct, int) else 0)}
    return out


# ---------------------------------------------------------------- HTTP
def auth_headers(conn):
    h = {"Content-Type": "application/json"}
    if conn["kind"] == "anthropic":
        if conn.get("api_key"):
            h["x-api-key"] = conn["api_key"]
        h["anthropic-version"] = ANTHROPIC_VERSION
    elif conn.get("api_key"):
        h["Authorization"] = "Bearer " + conn["api_key"]
    if conn.get("provider") == "openrouter":
        h["X-Title"] = "Synapse"
    return h


def build_request(conn, messages, tools):
    """(url, headers, body_dict) for one chat request."""
    if conn["kind"] == "anthropic":
        system, msgs, a_tools = openai_to_anthropic(messages, tools)
        body = {"model": conn["model"], "messages": msgs, "max_tokens": conn["max_tokens"], "temperature": conn["temperature"]}
        if system:
            body["system"] = system
        if a_tools:
            body["tools"] = a_tools
        return conn["api_base"] + "/messages", auth_headers(conn), body
    body = {"model": conn["model"], "messages": list(messages), "temperature": conn["temperature"], "max_tokens": conn["max_tokens"]}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    return conn["api_base"] + "/chat/completions", auth_headers(conn), body


def parse_response(conn, resp):
    if conn["kind"] == "anthropic":
        return anthropic_to_openai(resp)
    return resp


def test_connection(conn, timeout=15):
    """GET <api_base>/models. Returns {ok, status, models, error, provider, api_base}."""
    res = {"ok": False, "status": 0, "models": [], "error": "", "provider": conn.get("provider", ""), "api_base": conn.get("api_base", "")}
    if not conn.get("api_base"):
        res["error"] = "No Base URL configured."
        return res
    req = urllib.request.Request(conn["api_base"] + "/models", headers=auth_headers(conn), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            res["status"] = r.status
            raw = r.read().decode("utf-8", "replace")
        try:
            data = json.loads(raw)
        except ValueError:
            res["error"] = "The server answered, but not with a JSON model list."
            return res
        items = data.get("data") if isinstance(data, dict) else data
        if isinstance(data, dict) and not isinstance(items, list) and isinstance(data.get("models"), list):
            items = data["models"]
        models = []
        for it in items or []:
            if isinstance(it, dict):
                mid = it.get("id") or it.get("name") or it.get("model")
            else:
                mid = it
            if mid:
                models.append(str(mid))
        res["models"] = sorted(set(models), key=str.lower)
        res["ok"] = 200 <= r.status < 300
        if res["ok"] and not models:
            res["note"] = "Connected, but the server listed no models."
        return res
    except urllib.error.HTTPError as e:
        res["status"] = e.code
        try:
            body = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            body = ""
        hint = " (check the API key)" if e.code in (401, 403) else ""
        res["error"] = scrub("HTTP %s%s: %s" % (e.code, hint, body), conn.get("api_key"))
        return res
    except urllib.error.URLError as e:
        res["error"] = scrub("Cannot reach %s: %s" % (conn["api_base"], getattr(e, "reason", e)), conn.get("api_key"))
        return res
    except Exception as e:
        res["error"] = scrub("%s: %s" % (type(e).__name__, e), conn.get("api_key"))
        return res


def test_from_body(cfg, body):
    """Build a connection from the saved config overlaid with unsaved form values, then test it."""
    merged = dict(cfg)
    p = norm_provider(body.get("provider"))
    if p:
        merged["provider"] = p
        if p != active_provider(cfg) and not str(body.get("api_base") or "").strip():
            merged["api_base"] = PRESETS[p]["api_base"]
    if str(body.get("api_base") or "").strip():
        merged["api_base"] = str(body["api_base"]).strip()
    if str(body.get("model") or "").strip():
        merged["model"] = str(body["model"]).strip()
    k = str(body.get("api_key") or "").strip()
    if body.get("clear_api_key"):
        merged["api_key"] = ""
    elif k and not k.startswith("\u2022"):
        merged["api_key"] = k
    elif p and p != active_provider(cfg):
        # switching provider in the form: do not reuse another provider's saved key
        merged["api_key"] = ""
    conn = resolve(merged)
    if conn is None:
        eps = _legacy_endpoints(merged)
        if not eps:
            return {"ok": False, "status": 0, "models": [], "error": "No provider or endpoints configured."}
        base = eps[0]["url"].rstrip("/")
        conn = {"provider": "legacy", "kind": "openai", "api_base": normalize_api_base(base), "api_key": ""}
    return test_connection(conn)
