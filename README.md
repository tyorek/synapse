# Synapse

> Synapse is a local desktop AI assistant: a small standard-library Python server that serves a chat UI on 127.0.0.1 and lets a local LLM (Ollama, LM Studio, llama-server) or a frontier cloud API (xAI, OpenAI, Anthropic, OpenRouter, or any OpenAI-compatible endpoint) work on the computer it runs on, with web lookup, local interactive page rendering, Office document tools, voice dictation and notes, and guarded GitHub sync.

This repository holds the **Windows and Linux builds** of Synapse, including the upgrades from December 2026.

## Download & Install

**Windows, no Python needed (recommended).** Download `Synapse-Setup.exe` from the [latest release](https://github.com/tyorek/synapse/releases/latest) and run it. It installs `Synapse.exe` for your user account into `%LOCALAPPDATA%\Synapse`, adds a Start Menu shortcut, and opens Synapse at `http://127.0.0.1:8770`. If you prefer a portable copy, download `Synapse.exe` from the same release and double-click it; it starts the local server and opens the Synapse window. Both files bundle Python and the Office packages (openpyxl, python-docx, python-pptx).

**Windows, from source.** Install Python 3.9 or later, clone this repository, and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

`install.ps1` copies Synapse into `%LOCALAPPDATA%\Synapse`, installs the Office packages for your user, and adds a Start Menu shortcut. Use `-Python <path>` if Python is not on PATH, `-NoDeps` to skip the Office packages, and `-Launch` to start Synapse afterwards.

**Linux, from source.** Install Python 3.9 or later, clone this repository, and run:

```bash
bash install.sh
```

`install.sh` copies Synapse into `~/.local/share/synapse`, adds a `synapse` command in `~/.local/bin`, and adds an application-menu entry. Add `--launch` to start Synapse afterwards, and `--no-deps` to skip the Office packages. It installs openpyxl, python-docx and python-pptx for your user with pip; if pip is missing or the distribution blocks system-wide pip installs (PEP 668, for example Ubuntu 24.04 and Linux Mint 22), it retries with `--break-system-packages` and then with a temporary virtual environment that installs into `~/.local/lib/python3.x/site-packages`. Start Synapse with `synapse` (make sure `~/.local/bin` is on `PATH`), from the application menu, or with `python3 ~/.local/share/synapse/local_qwen_agent.py`, then open `http://127.0.0.1:8770`. Linux settings, chats and renders live in `~/.local/state/local-qwen-agent/`. Notes are saved in your Documents folder under `Synapse Notes`; if Documents is synced by Nextcloud to `~/Nextcloud/Documents`, that folder is used.

After Synapse opens, click **Model / API** in the top bar to connect a local LLM (Ollama, LM Studio, llama-server) or a cloud API (xAI, OpenAI, Anthropic, OpenRouter, or any OpenAI-compatible endpoint). See [Connecting a model](#connecting-a-model).

## Features

- **Local chat with tools.** `list_dir`, `read_file`, `search_files`, `file_info`, `system_info`, `run_command` and `write_file`. Read-only tools and clearly read-only commands run directly; changes wait for approval unless run-on-its-own mode is on. Secret locations (SSH keys, password stores, browser credential stores, vaults) are blocked.
- **Web lookup (`/web`).** `web_search` (DuckDuckGo, Bing fallback) and `fetch_url`, limited to public http(s) sites on ports 80/443; local and private addresses are refused.
- **Interactive pages.** `render_page` and `list_renders` show self-contained HTML pages (diagrams, charts, dashboards, maps) as preview cards in the chat, with a fullscreen panel and an open-in-tab link.
- **Office documents.** `office_read`, `office_write_excel`, `office_write_word` and `office_write_pptx` read and write `.xlsx`, `.docx` and `.pptx` files locally (openpyxl, python-docx, python-pptx).
- **Voice dictation and notes.** A microphone dictation button, read-aloud for replies, and a Dictate / Notes drawer with live dictation into an editable pad, audio note recording, Copy All, Save as `.md` or `.docx`, and Send to Synapse. `save_note` and `list_notes` let the model save and list notes in the user's `Documents/Synapse Notes` folder. Dictation and read-aloud use the browser's speech features by default. For browsers without them (for example Brave on Linux, which has no speech recognition service and no speech voices), optional local CPU-only speech can be installed next to the app: a `speech-venv` virtual environment with `faster-whisper` (Whisper `base.en`, int8 on CPU) and `piper-tts` (voice `en_US-lessac-medium`), with the models in `speech-models/`. Pin `av<19`, because newer PyAV releases break faster-whisper's audio decoding. With it installed, the page records the microphone and posts the audio to `/api/stt`, and read-aloud plays WAV audio from `/api/tts`; the speech worker runs on the CPU only and unloads after 5 minutes idle. `GET /api/speech` reports whether local speech is available. Without it, Synapse falls back to the browser.
- **Guarded GitHub sync.** `github_status` and `github_guard_check` are read-only. `github_commit_push` commits and pushes only repos directly inside the workspace `GitHub` folder, runs the sanitization guard (`guard.py`) before committing, and aborts if the guard fails. It never uses `--no-verify`.
- **Model / API providers.** A **Model / API** button in the top bar opens settings for the provider, Base URL, model, API key, temperature and max tokens, with a Test Connection button that lists the models the server offers. See [Connecting a model](#connecting-a-model).
- **Desktop control (built-in MCP server).** `computer_mcp.py` is a local Model Context Protocol server that Synapse starts over stdio and exposes to the model as one tool, `use_computer`. Read-only actions: `screenshot` (full desktop, `target='active'`, or a `region` `[x,y,w,h]`; returns the saved PNG path, the open windows and, when Tesseract is installed, the text on screen read by OCR), `read_image`, `list_windows` and `cursor_position`. Desktop actions: `move`, `click`, `double_click`, `right_click`, `middle_click`, `drag`, `scroll`, `type`, `key`, `focus_window` and `wait`. On Linux it uses KDE Plasma Wayland (spectacle, KWin scripting and dotool); on Windows it uses the standard-library `ctypes` Win32 APIs plus Pillow for screenshots. Screenshots and `read_image` results are also shown to the model directly when the connected model supports vision, and images can be pasted, dropped or attached in the chat. Read-only actions run directly; actions that operate the desktop wait for approval unless run-on-its-own mode is on. Set `"computer_mcp": false` in `config.json` to turn it off, or `"computer_mcp_dry_run": true` to log desktop actions without performing them. Frozen builds can run the server themselves with `--mcp-server`.
- **Stop / override.** Stop phrases and the Stop button cancel the running turn (`stopctl.py`).
- **Adjustable compaction.** A **Compact @** control beside the context meter sets when earlier turns are summarized, from 32k to 160k tokens (default 96k). The check uses the model's reported prompt token count, and an image counts as about 2,000 tokens instead of the length of its encoded data.
- **Stopped tasks stay stopped.** Stop phrases and the Stop button also write a cancellation marker into the history the model reads, so a later unrelated message is answered instead of resuming the stopped task. The stopped task stays in the chat and can be resumed if you ask.
- **Image uploads.** Images pasted, dropped, or attached in the chat are shown as thumbnails you can click to enlarge. The four most recent uploads stay attached as images through compaction.
- **Browser control.** `synapse_browser.py` adds one `browser` tool that drives Chrome or Brave through the Synapse Side Panel extension in `browser-extension/`. Browser control is off until it is turned on in the extension panel, and the extension pairs with a token stored in the local data folder, not in this repository. On Windows, requests from a different Windows account are rejected.
- **All-users install.** Each Windows account gets its own agent port and its own data folder under `%LOCALAPPDATA%\LocalQwenAgent`; one shared relay reaches the model server.

## Files

| File | What it is |
|---|---|
| `install.ps1` | One-command Windows source installer (per user, into `%LOCALAPPDATA%\Synapse`) |
| `install.sh` | Linux source installer (per user, into `~/.local/share/synapse`) |
| `local_qwen_agent.py` | The agent server, chat UI, tool loop, approvals and built-in tools |
| `synapse_providers.py` | Provider presets, Base URL normalization, API key handling and the Anthropic Messages API adapter |
| `config.example.json` | Example `config.json` files for a local LLM, frontier APIs, a custom endpoint and legacy multi-endpoint failover |
| `computer_mcp.py` | Built-in MCP server (stdio JSON-RPC) behind the `use_computer` desktop tool, for Linux and Windows |
| `synapse_extras.py` | Web, render, Office, notes and GitHub tools (imported by `local_qwen_agent.py`) |
| `stopctl.py` | Stop / override detection and cancellation |
| `synapse_browser.py` | Browser control bridge used by the `browser` tool |
| `browser-extension/` | Chrome/Brave Side Panel extension (version 1.1.2) for the side panel and browser control |
| `speech_worker.py` | Optional local CPU-only speech worker (faster-whisper dictation, Piper read-aloud), started on demand from `speech-venv` |
| `qwen_tunnel.py` | Local relay on 127.0.0.1:18080 that forwards to the model server over SSH |
| `synapse-launch.ps1` | Per-account launcher: starts the agent, the relay (relay owner only) and the tray helper |
| `synapse_tray.ps1` | Notification-area icon and window show/hide helper |
| `proc_owner.py` | Prints the SID of the account that owns a process (used by the launcher) |
| (icons) | `synapse.ico` and `synapse.png` are used by the installed app but are not published here, because the publishing guard does not accept binary files |

## Setup notes

- Install into `C:\ProgramData\Synapse` with a Python 3 runtime in `C:\ProgramData\Synapse\python`. For the Office tools run `python -m pip install openpyxl python-docx python-pptx` with that Python.
- The model provider is read from each account's `config.json` (see [Connecting a model](#connecting-a-model)); none are hard-coded. Addresses in `qwen_tunnel.py` and the default supervisor URL (`192.0.2.x`, documentation examples) must be changed to your own, or set `SYNAPSE_SUPERVISOR_URL`.
- In `synapse-launch.ps1`, set `$RelayOwner` to the account that runs the shared relay.
- The `@grok` callout and the training-trace / RAG hooks talk to a supervisor service and are optional; without it they fail quietly.
- The GitHub tools expect a workspace folder named `Grok workspace` containing `GitHub\` clones and the local `github-sync` guard.

## Connecting a model

Synapse talks to any local LLM server with an OpenAI-compatible API, and to the xAI, OpenAI, OpenRouter and Anthropic APIs. Start it with `python local_qwen_agent.py`, open the Synapse window, and click **Model / API** in the top bar:

1. Pick a **Provider**. The Base URL and a suggested model are filled in.
2. Paste an **API key** if the provider needs one. The key is stored only in your local `config.json` and is never shown again; the settings page only reports whether a key is saved and its last 4 characters.
3. Click **Test Connection**. On success the Model field offers the models the server reported.
4. Click **Save**. The change applies immediately, with no restart.

| Provider | Default Base URL | API key | Environment fallback |
|---|---|---|---|
| Ollama | `http://127.0.0.1:11434/v1` | none | |
| LM Studio | `http://127.0.0.1:1234/v1` | none | |
| llama-server | `http://127.0.0.1:8080/v1` | none (unless started with `--api-key`) | |
| xAI (Grok) | `https://api.x.ai/v1` | required | `XAI_API_KEY` |
| OpenAI | `https://api.openai.com/v1` | required | `OPENAI_API_KEY` |
| Anthropic (Claude) | `https://api.anthropic.com/v1` | required | `ANTHROPIC_API_KEY` |
| OpenRouter | `https://openrouter.ai/api/v1` | required | `OPENROUTER_API_KEY` |
| Custom OpenAI-compatible | your server, e.g. vLLM, Groq, Together, LocalAI or a self-hosted gateway | optional | `SYNAPSE_API_KEY` |

The Base URL can be entered with or without `/v1` (`http://localhost:11434` and `http://localhost:11434/v1` both work). `SYNAPSE_PROVIDER`, `SYNAPSE_API_BASE` and `SYNAPSE_MODEL` set defaults when `config.json` does not.

The same settings can be written by hand in `config.json` in the data folder (`%LOCALAPPDATA%\LocalQwenAgent\config.json` on Windows, `~/.local/state/local-qwen-agent/config.json` on Linux); see `config.example.json`:

```json
{
  "provider": "ollama",
  "api_base": "http://127.0.0.1:11434/v1",
  "model": "qwen3:8b",
  "temperature": 0.3,
  "max_tokens": 8192
}
```

For a cloud API, set `"provider": "xai"` (or `openai`, `anthropic`, `openrouter`) and either add `"api_key"` or set the matching environment variable. Anthropic is called through its native Messages API; Synapse translates tool calls and tool results for you. Tool use needs a model that supports tool calling.

Existing installs that use an `endpoints` list (server roots with failover and `/health` checks) keep working unchanged as long as `provider` is not set. Choosing a provider in the settings switches that install to the single-provider setup.

## Syncing chats and renders between computers

Each user's `config.json` can point the chats and renders folders at a synced folder, so the same conversations and rendered pages show up on every computer that syncs it:

```json
{
  "chats_dir": "~/Nextcloud/Documents/Synapse Data/chats",
  "renders_dir": "~/Nextcloud/Documents/Synapse Data/renders"
}
```

`~` and environment variables are expanded, and the folders are created if they do not exist. If a key is not set, `SYNAPSE_CHATS_DIR` / `SYNAPSE_RENDERS_DIR` are checked, then the defaults (`chats` and `renders` in the data folder) are used. `config.json` is per user (`%LOCALAPPDATA%\LocalQwenAgent\config.json` on Windows, `~/.local/state/local-qwen-agent/config.json` on Linux), so on a shared computer each account keeps its own folders unless that account sets its own paths. Chat files are written atomically through a hidden temporary file, and hidden, temporary and sync-conflict files are ignored. Synapse checks the chats folder for new, changed or deleted files when the chat list or a chat is opened and before a new message is added to a chat, so changes synced from another computer appear without restarting; a chat that is running a turn or waiting for approval is not reloaded, and an unreadable or half-synced file is skipped. Rendered pages found in the renders folder are listed even if they are missing from `index.json`.

## Disclaimer

This repository is shared **as is**, for reference and learning. It is a personal project, not a product, and it comes with no support.

- **No warranty.** Everything here (code, scripts and documentation) is provided without warranty of any kind, express or implied, including fitness for a particular purpose. It may contain bugs, errors or omissions.
- **No commitment to maintain.** The author makes no commitment to fix bugs, answer questions, upgrade or update this repository beyond what is provided here. Any future updates are made purely on a voluntary basis, at the author's sole discretion, and may stop at any time.
- **You are solely responsible.** Any review, adaptation, configuration, testing, deployment or operation of this material is solely the responsibility of the person using it.
- **No liability.** To the fullest extent permitted by law, the author is not liable for any damages or losses of any kind arising from the use or misuse of this material, including but not limited to data loss, security incidents, damage to hardware or other property, and any physical or digital harm.
- **Review before running.** This assistant can run commands and write files on the computer it is installed on. Read the approval and secret-blocking rules, and test it on a non-critical machine first.

## License

The code and documentation in this repository are released under the [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE), a source-available license, unless a file or folder states otherwise.
