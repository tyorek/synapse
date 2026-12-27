# Synapse

> Synapse is a local desktop AI assistant for Qwen: a small standard-library Python server that serves a chat UI on 127.0.0.1 and lets a local Qwen model (OpenAI-compatible llama-server) work on the computer it runs on, with web lookup, local interactive page rendering, Office document tools, voice dictation and notes, and guarded GitHub sync.

This repository holds the **Windows all-users build** of Synapse, including the upgrades from December 2026.

## Features

- **Local chat with tools.** `list_dir`, `read_file`, `search_files`, `file_info`, `system_info`, `run_command` and `write_file`. Read-only tools and clearly read-only commands run directly; changes wait for approval unless run-on-its-own mode is on. Secret locations (SSH keys, password stores, browser credential stores, vaults) are blocked.
- **Web lookup (`/web`).** `web_search` (DuckDuckGo, Bing fallback) and `fetch_url`, limited to public http(s) sites on ports 80/443; local and private addresses are refused.
- **Interactive pages.** `render_page` and `list_renders` show self-contained HTML pages (diagrams, charts, dashboards, maps) as preview cards in the chat, with a fullscreen panel and an open-in-tab link.
- **Office documents.** `office_read`, `office_write_excel`, `office_write_word` and `office_write_pptx` read and write `.xlsx`, `.docx` and `.pptx` files locally (openpyxl, python-docx, python-pptx).
- **Voice dictation and notes.** A microphone dictation button, read-aloud for replies, and a Dictate / Notes drawer with live dictation into an editable pad, audio note recording, Copy All, Save as `.md` or `.docx`, and Send to Synapse. `save_note` and `list_notes` let the model save and list notes in the user's `Documents\Synapse Notes` folder.
- **Guarded GitHub sync.** `github_status` and `github_guard_check` are read-only. `github_commit_push` commits and pushes only repos directly inside the workspace `GitHub` folder, runs the sanitization guard (`guard.py`) before committing, and aborts if the guard fails. It never uses `--no-verify`.
- **Stop / override.** Stop phrases and the Stop button cancel the running turn (`stopctl.py`).
- **All-users install.** Each Windows account gets its own agent port and its own data folder under `%LOCALAPPDATA%\LocalQwenAgent`; one shared relay reaches the model server.

## Files

| File | What it is |
|---|---|
| `local_qwen_agent.py` | The agent server, chat UI, tool loop, approvals and built-in tools |
| `synapse_extras.py` | Web, render, Office, notes and GitHub tools (imported by `local_qwen_agent.py`) |
| `stopctl.py` | Stop / override detection and cancellation |
| `qwen_tunnel.py` | Local relay on 127.0.0.1:18080 that forwards to the model server over SSH |
| `synapse-launch.ps1` | Per-account launcher: starts the agent, the relay (relay owner only) and the tray helper |
| `synapse_tray.ps1` | Notification-area icon and window show/hide helper |
| `proc_owner.py` | Prints the SID of the account that owns a process (used by the launcher) |
| (icons) | `synapse.ico` and `synapse.png` are used by the installed app but are not published here, because the publishing guard does not accept binary files |

## Setup notes

- Install into `C:\ProgramData\Synapse` with a Python 3 runtime in `C:\ProgramData\Synapse\python`. For the Office tools run `python -m pip install openpyxl python-docx python-pptx` with that Python.
- Model endpoints are read from each account's `config.json`; none are hard-coded. Addresses in `qwen_tunnel.py` and the default supervisor URL (`192.0.2.x`, documentation examples) must be changed to your own, or set `SYNAPSE_SUPERVISOR_URL`.
- In `synapse-launch.ps1`, set `$RelayOwner` to the account that runs the shared relay.
- The `@grok` callout and the training-trace / RAG hooks talk to a supervisor service and are optional; without it they fail quietly.
- The GitHub tools expect a workspace folder named `Grok workspace` containing `GitHub\` clones and the local `github-sync` guard.

## Disclaimer

This repository is shared **as is**, for reference and learning. It is a personal project, not a product, and it comes with no support.

- **No warranty.** Everything here (code, scripts and documentation) is provided without warranty of any kind, express or implied, including fitness for a particular purpose. It may contain bugs, errors or omissions.
- **No commitment to maintain.** The author makes no commitment to fix bugs, answer questions, upgrade or update this repository beyond what is provided here. Any future updates are made purely on a voluntary basis, at the author's sole discretion, and may stop at any time.
- **You are solely responsible.** Any review, adaptation, configuration, testing, deployment or operation of this material is solely the responsibility of the person using it.
- **No liability.** To the fullest extent permitted by law, the author is not liable for any damages or losses of any kind arising from the use or misuse of this material, including but not limited to data loss, security incidents, damage to hardware or other property, and any physical or digital harm.
- **Review before running.** This assistant can run commands and write files on the computer it is installed on. Read the approval and secret-blocking rules, and test it on a non-critical machine first.

## License

The code and documentation in this repository are released under the [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE), a source-available license, unless a file or folder states otherwise.
