#!/usr/bin/env bash
# Install or update research_brain into immutable side-by-side version slots under the user data folder:
#   macOS  ~/Library/Application Support/research_brain/app/
#   Linux  ~/.local/share/research_brain/app/
#
#   ./install.sh                         from a checkout or an unpacked release folder
#   RB_SOURCE=/path/to/wheel.whl ./install.sh
#
# Your library lives in <data_dir>/profiles/ and is never touched. Re-running updates atomically.
# Options: RB_EMBEDDINGS=1 also installs sentence-transformers (~500 MB); RB_NO_UV=1 skips uv; RB_NO_DESKTOP=1 skips the app icon.
set -euo pipefail

UV_VERSION="0.13.12"
UV_INSTALLER_SHA256="7652f135d4710dcc40f4b243598d94a72b4f13bad3115ce560d66240fb6681a5"

TERMINAL_PATH="$PATH"

sha256_of() {
  if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
  elif command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  fi
}

HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || pwd)"
SRC="${RB_SOURCE:-}"
if [ -z "$SRC" ]; then
  if [ -f "$HERE/latest.json" ]; then SRC="$HERE"
  elif [ -f "$HERE/pyproject.toml" ] && [ -d "$HERE/src/research_brain" ]; then SRC="$HERE"
  else echo "Set RB_SOURCE to a research_brain wheel or release folder." >&2; exit 2; fi
fi

CONSTRAINTS=""
if [ -d "$SRC" ] && [ -f "$SRC/latest.json" ]; then
  UPDATE_SOURCE="$(cd "$SRC" && pwd)"
  WHEEL_NAME="$(sed -n 's/.*"wheel": *"\([^"]*\)".*/\1/p' "$SRC/latest.json" | head -n1)"
  [ -n "$WHEEL_NAME" ] && [ -f "$UPDATE_SOURCE/$WHEEL_NAME" ] || { echo "latest.json in $SRC names a wheel that isn't there" >&2; exit 2; }
  for f in "$WHEEL_NAME" constraints.txt; do
    [ -f "$UPDATE_SOURCE/$f" ] || continue
    WANT="$(tr -d '\n' < "$UPDATE_SOURCE/latest.json" | sed -n 's/.*"'"$f"'": *"\([0-9a-fA-F]\{64\}\)".*/\1/p' | tr 'A-F' 'a-f')"
    HAVE="$(sha256_of "$UPDATE_SOURCE/$f")"
    if [ -n "$WANT" ] && [ -n "$HAVE" ] && [ "$WANT" != "$HAVE" ]; then
      echo "$f in $UPDATE_SOURCE does not match the SHA-256 in latest.json. Download the release again." >&2
      exit 2
    fi
  done
  SRC="$UPDATE_SOURCE/$WHEEL_NAME"
  [ -f "$UPDATE_SOURCE/constraints.txt" ] && CONSTRAINTS="$UPDATE_SOURCE/constraints.txt"
fi
[ -z "$CONSTRAINTS" ] && [ -f "$HERE/constraints.txt" ] && CONSTRAINTS="$HERE/constraints.txt"

RB_TMP="$(mktemp -d "${TMPDIR:-/tmp}/rb-install.XXXXXX")"
trap 'rm -rf "$RB_TMP"' EXIT

download() {  # URL FILE
  if command -v curl >/dev/null 2>&1; then curl -LsSf "$1" -o "$2"; else wget -qO "$2" "$1"; fi
}

# Bootstrap uv if missing (uv brings its own Python 3.12).
if [ "${RB_NO_UV:-}" != 1 ] && [ -x "$HOME/.local/bin/uv" ]; then export PATH="$PATH:$HOME/.local/bin"; fi
NO_PYTHON="It needs Python 3.10 or newer, with its venv and ensurepip modules. Install that, then run this installer again."
if command -v uv >/dev/null 2>&1 || [ "${RB_NO_UV:-}" = 1 ]; then :
elif ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
  NO_PYTHON="It downloads what it needs with curl or wget, and this computer has neither. Install curl (on Ubuntu or Debian: sudo apt install curl), then run this installer again."
else
  NO_PYTHON="It couldn't download uv, which brings the Python it needs, from github.com. Check the internet connection, then run this installer again."
  echo "→ Installing uv $UV_VERSION (into ~/.local/bin)"
  UV_SH="$RB_TMP/uv-installer.sh"
  if download "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-installer.sh" "$UV_SH" \
     && [ "$(sha256_of "$UV_SH")" = "$UV_INSTALLER_SHA256" ] \
     && sh "$UV_SH" >"$RB_TMP/uv.log" 2>&1; then
    export PATH="$HOME/.local/bin:$PATH"
  else
    echo "  Couldn't install uv; falling back to system Python."
    if [ -s "$RB_TMP/uv.log" ]; then tail -n 3 "$RB_TMP/uv.log" | sed 's/^/  /'; fi
  fi
fi

UV_BIN="$(command -v uv 2>/dev/null || true)"
if [ -n "$UV_BIN" ]; then
  "$UV_BIN" python install 3.12 >/dev/null 2>&1 || true
  BOOT_PY="$("$UV_BIN" python find 3.12 2>/dev/null || true)"
else
  BOOT_PY=""
fi
if [ -z "$BOOT_PY" ]; then
  if [ -n "$UV_BIN" ]; then NEEDS=venv; else NEEDS="venv, ensurepip"; fi  # (Debian and Ubuntu leave ensurepip out: no venv then)
  for py in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$py" >/dev/null 2>&1 && "$py" -c "import sys, $NEEDS; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
      BOOT_PY="$(command -v "$py")"; break
    fi
  done
fi
[ -n "$BOOT_PY" ] || { echo "research brain is not installed. $NO_PYTHON" >&2; exit 1; }

# If installing from a source checkout directory, build a wheel into $RB_TMP first.
WHEEL="$SRC"
if [ -d "$SRC" ] && [ -f "$SRC/pyproject.toml" ]; then
  echo "→ Building wheel from $SRC"
  if [ -n "$UV_BIN" ]; then
    "$UV_BIN" build --wheel --out-dir "$RB_TMP" "$SRC" >/dev/null
  else
    "$BOOT_PY" -m build --wheel --outdir "$RB_TMP" "$SRC" >/dev/null
  fi
  WHEEL="$(ls "$RB_TMP"/research_brain-*.whl | head -n1)"
fi
[ -f "$WHEEL" ] || { echo "Wheel not found: $WHEEL" >&2; exit 2; }

echo "→ Installing into side-by-side slot layout"
STAGE_DIR="$RB_TMP/unpacked"
"$BOOT_PY" - "$WHEEL" "$STAGE_DIR" "$CONSTRAINTS" "$UV_BIN" "${RB_EMBEDDINGS:-0}" <<'PY'
import os, re, sys, zipfile
from pathlib import Path

wheel, stage, cons, uv_bin, emb = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5] == "1"
with zipfile.ZipFile(wheel, "r") as zf:
    zf.extractall(stage)
sys.path.insert(0, str(stage))
from research_brain import __version__, slots

cons_path = Path(cons) if cons and Path(cons).is_file() else None
try:
    staged = slots.stage_update(wheel, __version__, cons_path, uv_bin=uv_bin or None, uv_python="3.12", embeddings=emb)
except slots.SlotError as e:
    sys.exit(f"research brain is not installed. {e}\nNothing of yours was changed. Once that is put right, run this installer again.")
slots.activate(staged["version"], staged["deps_hash"])
shim = slots.write_shim()
slots.cleanup_old()
print(f"SLOT_SHIM={shim}")
print(f"SLOT_VERSION={staged['version']}")
PY

if [ -n "${RB_DATA_DIR:-}" ]; then
  DATA_DIR="$RB_DATA_DIR"
elif [ "$(uname -s)" = "Darwin" ]; then
  DATA_DIR="$HOME/Library/Application Support/research_brain"
else
  DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/research_brain"
fi

mkdir -p "$HOME/.local/bin"
WRAPPER="$HOME/.local/bin/research-brain"
# versions before 2.9 were put there with `uv tool install`: that copy goes, with its command, which is a link into it
if [ -n "$UV_BIN" ] && [ -d "$("$UV_BIN" tool dir 2>/dev/null)/research-brain" ]; then
  "$UV_BIN" tool uninstall research-brain >/dev/null 2>&1 || true
fi
rm -f "$WRAPPER"
cat > "$WRAPPER" <<EOF
#!/bin/sh
if [ -n "\${RB_DATA_DIR:-}" ]; then APP_DIR="\$RB_DATA_DIR/app"; else APP_DIR="$DATA_DIR/app"; fi
exec "$BOOT_PY" "\$APP_DIR/bin/shim.py" "\$@"
EOF
chmod 755 "$WRAPPER"
export PATH="$HOME/.local/bin:$PATH"

echo "→ Installed: $("$WRAPPER" --version)"
if [ "${RB_NO_DESKTOP:-}" != 1 ]; then
  if APP_MSG="$("$WRAPPER" install-app 2>&1)"; then echo "$APP_MSG" | sed 's/^/  /'
  else echo "  ! Couldn't add the app entry: $APP_MSG"; fi
fi
echo "  Open it from the app icon, or with: research-brain open"
# a program can't add a folder to the terminal it was started from
case ":$TERMINAL_PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *)
    case "${SHELL:-}" in
      */zsh) NEW=("$HOME/.zshrc" "$HOME/.zshenv") ;;
      */fish) NEW=("$HOME/.config/fish") ;;
      *) NEW=("$HOME/.bashrc") ;;
    esac
    LOGIN=("$HOME/.profile" "$HOME/.bash_profile" "$HOME/.bash_login" "$HOME/.zprofile")
    if [ "$(uname -s)" = Darwin ]; then NEW+=("${LOGIN[@]}"); fi  # there every new terminal logs in
    if grep -rqs '\.local/bin' "${NEW[@]}"; then echo "  In this terminal the command isn't found yet: open a new one to use it."
    elif grep -qs '\.local/bin' "${LOGIN[@]}"; then echo "  The command is found once you have logged out of the computer and in again."
    else echo "  The command isn't found by its name alone, because $HOME/.local/bin is not in your PATH."; fi
    echo "  This works right away:  ~/.local/bin/research-brain open"
    ;;
esac
