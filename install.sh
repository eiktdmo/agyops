#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
XDG_DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
BIN_DST="$HOME/.local/bin/agyops"
DESKTOP_FILE="$XDG_DATA/applications/agyops.desktop"

if [ "${1:-}" = "--uninstall" ]; then
    rm -f "$BIN_DST" "$DESKTOP_FILE" "$XDG_DATA/icons/hicolor/256x256/apps/agyops.png"
    if [ "$(uname -s)" = "Linux" ]; then
        command -v xdg-user-dir >/dev/null 2>&1 && rm -f "$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")/agyops.desktop" || true
        command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$XDG_DATA/icons/hicolor" >/dev/null 2>&1 || true
        command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$XDG_DATA/applications" >/dev/null 2>&1 || true
        command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 >/dev/null 2>&1 || true
    fi
    echo "Uninstalled AgyOps."
    exit 0
fi

PY_BIN=""
for cand in "${AGYOPS_PYTHON:-}" "$(command -v python3 || true)" "/usr/bin/python3"; do
    if [ -n "$cand" ] && [ -x "$cand" ] && "$cand" -c "import sys; assert sys.version_info >= (3, 10)" >/dev/null 2>&1; then
        PY_BIN="$cand"
        break
    fi
done

if [ -z "$PY_BIN" ]; then
    echo "[ERROR] Python 3.10+ is required for AgyOps." >&2
    exit 1
fi

if [ ! -d "$SCRIPT_DIR/.venv" ]; then
    "$PY_BIN" -m venv "$SCRIPT_DIR/.venv"
fi

"$SCRIPT_DIR/.venv/bin/pip" install --upgrade pip >/dev/null
"$SCRIPT_DIR/.venv/bin/pip" install -e "$SCRIPT_DIR"

mkdir -p "$HOME/.local/bin"
cat > "$BIN_DST" <<EOF
#!/usr/bin/env bash
exec "$SCRIPT_DIR/.venv/bin/agyops" "\$@"
EOF
chmod +x "$BIN_DST"

if [ "$(uname -s)" = "Linux" ]; then
    if [ -f "$SCRIPT_DIR/assets/icon-256.png" ]; then
        mkdir -p "$XDG_DATA/icons/hicolor/256x256/apps"
        cp -f "$SCRIPT_DIR/assets/icon-256.png" "$XDG_DATA/icons/hicolor/256x256/apps/agyops.png"
    fi
    mkdir -p "$XDG_DATA/applications"
    cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=AgyOps
Comment=Unified VPN, SSH & Multi-Cluster HPC Control Center
Exec="$BIN_DST"
Icon=agyops
StartupWMClass=agyops
Terminal=false
Categories=System;Science;Network;
EOF

    if command -v xdg-user-dir >/dev/null 2>&1; then
        DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
        if [ -n "$DESKTOP_DIR" ] && [ -d "$DESKTOP_DIR" ]; then
            cp "$DESKTOP_FILE" "$DESKTOP_DIR/agyops.desktop"
            chmod +x "$DESKTOP_DIR/agyops.desktop"
            command -v gio >/dev/null 2>&1 && gio set "$DESKTOP_DIR/agyops.desktop" metadata::trusted true 2>/dev/null || true
        fi
    fi
    command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$XDG_DATA/icons/hicolor" >/dev/null 2>&1 || true
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$XDG_DATA/applications" >/dev/null 2>&1 || true
    command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 >/dev/null 2>&1 || true
fi

echo "Installed agyops -> $BIN_DST"
