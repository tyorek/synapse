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
for f in local_qwen_agent.py synapse_extras.py synapse_providers.py stopctl.py qwen_tunnel.py \
         proc_owner.py config.example.json LICENSE README.md synapse.png synapse.ico; do
  [ -f "$SRC/$f" ] && cp -f "$SRC/$f" "$DEST/"
done

if [ "$NODEPS" -eq 0 ]; then
  echo "Installing Office packages (openpyxl, python-docx, python-pptx)..."
  "$PY" -m pip install --quiet --disable-pip-version-check --user openpyxl python-docx python-pptx \
    || echo "Warning: Office packages could not be installed; the Office tools will report that they are missing." >&2
fi

mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/synapse" <<EOF
#!/usr/bin/env bash
exec "$PY" "$DEST/local_qwen_agent.py" "$@"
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
