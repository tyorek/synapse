#!/usr/bin/env bash
# Synapse source installer for Linux.
# Installs Synapse for the current user into ~/.local/share/synapse, installs the
# Office packages for that user, and adds an application-menu entry.
#
#   bash install.sh
#   bash install.sh --launch
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/synapse"
LAUNCH=0
NODEPS=0
for a in "$@"; do
  case "$a" in
    --launch) LAUNCH=1 ;;
    --no-deps) NODEPS=1 ;;
    *) echo "Unknown option: $a" >&2; exit 2 ;;
  esac
done

PY="$(command -v python3 || true)"
if [ -z "$PY" ] || ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo "Python 3.9 or later was not found. Install python3 with your package manager." >&2
  exit 1
fi
echo "Using Python: $PY"

mkdir -p "$DEST"
for f in local_qwen_agent.py computer_mcp.py synapse_extras.py synapse_providers.py synapse_browser.py stopctl.py qwen_tunnel.py \
         proc_owner.py speech_worker.py config.example.json LICENSE README.md synapse.png synapse.ico; do
  [ -f "$SRC/$f" ] && cp -f "$SRC/$f" "$DEST/"
done
if [ -d "$SRC/browser-extension" ]; then
  rm -rf "$DEST/browser-extension"
  cp -R "$SRC/browser-extension" "$DEST/"
fi

office_ok() { "$PY" -c 'import openpyxl, docx, pptx' >/dev/null 2>&1; }

install_office() {
  # 1) pip, if this Python has it (retry with --break-system-packages on PEP 668 distros
  #    such as Ubuntu 24.04 / Debian 12 and newer, which refuse plain pip installs).
  if "$PY" -m pip --version >/dev/null 2>&1; then
    "$PY" -m pip install --quiet --disable-pip-version-check --user openpyxl python-docx python-pptx >/dev/null 2>&1 ||
      "$PY" -m pip install --quiet --disable-pip-version-check --user --break-system-packages openpyxl python-docx python-pptx >/dev/null 2>&1 || true
    office_ok && return 0
  fi
  # 2) No pip (or pip could not install): use a temporary virtual environment's pip and
  #    install into this user's site-packages, which the system python3 reads.
  if "$PY" -m venv --help >/dev/null 2>&1; then
    local tmp user_site
    tmp="$(mktemp -d)"
    user_site="$("$PY" -c 'import site; print(site.getusersitepackages())')"
    if "$PY" -m venv "$tmp/venv" >/dev/null 2>&1 && [ -n "$user_site" ]; then
      "$tmp/venv/bin/pip" install --quiet --disable-pip-version-check --target "$user_site" openpyxl python-docx python-pptx >/dev/null 2>&1 || true
    fi
    rm -rf "$tmp"
    office_ok && return 0
  fi
  return 1
}

if [ "$NODEPS" -eq 0 ]; then
  if office_ok; then
    echo "Office packages (openpyxl, python-docx, python-pptx) are already installed."
  else
    echo "Installing Office packages (openpyxl, python-docx, python-pptx)..."
    if install_office; then
      echo "Office packages installed."
    else
      echo "Warning: Office packages could not be installed; the Office tools will report that they are missing." >&2
      echo "         Install them with your package manager (for example: sudo apt install python3-openpyxl python3-docx python3-pip," >&2
      echo "         then python3 -m pip install --user --break-system-packages python-pptx) or rerun with --no-deps." >&2
    fi
  fi
fi

mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/synapse" <<EOF
#!/usr/bin/env bash
exec "$PY" "$DEST/local_qwen_agent.py" "\$@"
EOF
chmod +x "$HOME/.local/bin/synapse"

APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPS"
cat > "$APPS/synapse.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Synapse
Comment=Local desktop AI assistant
Exec=$PY $DEST/local_qwen_agent.py
Terminal=false
Categories=Utility;
EOF

echo "Synapse installed to $DEST"
echo "Start it with: synapse   (make sure ~/.local/bin is on PATH), or from the application menu."
echo 'Open Synapse, then click "Model / API" in the top bar to connect a local LLM or a cloud API.'
if [ "$LAUNCH" -eq 1 ]; then
  nohup "$PY" "$DEST/local_qwen_agent.py" >/dev/null 2>&1 &
fi
