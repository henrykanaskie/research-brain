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

stop() {  # WHY [WHAT A PROGRAM SAID]: a full disk has other names in some of them, a failed download for one
  case "${2:-}" in
    *"o space left"*|*"os error 28)"*|*"quota exceeded"*|*"Wrote only"*|*"curl: (23)"*) set -- "The disk is full: research brain needs about 600 MB." ;;
  esac
  echo "research brain is not installed. $1" >&2
  echo "Nothing of yours was changed. Once that is put right, run this installer again." >&2
  exit 1
}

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

if [ -n "${RB_DATA_DIR:-}" ]; then
  DATA_DIR="$RB_DATA_DIR"
elif [ "$(uname -s)" = "Darwin" ]; then
  DATA_DIR="$HOME/Library/Application Support/research_brain"
else
  DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/research_brain"
fi

# Where the program goes and where its command goes: can files be written there, and programs run (not every disk lets them)?
BIN_DIR="$HOME/.local/bin"
for DIR in "$BIN_DIR" "$DATA_DIR"; do
  TRY="$DIR/.rb-try.$$"
  if ! SAID="$({ mkdir -p "$DIR" && printf '#!/bin/sh\n' >"$TRY" && chmod 755 "$TRY"; } 2>&1)"; then
    rm -f "$TRY" 2>/dev/null || true
    stop "It can't write in $DIR: ${SAID##*: }." "$SAID"
  fi
  "$TRY" 2>/dev/null || { rm -f "$TRY"; stop "The disk that $DIR is on lets no programs run (it is mounted with noexec, for example). Ask whoever looks after this computer."; }
  rm -f "$TRY"
done
DATA_DIR="$(cd "$DATA_DIR" && pwd)"  # whole, without a slash at its end
[ -z "${RB_DATA_DIR:-}" ] || export RB_DATA_DIR="$DATA_DIR"
case "$DATA_DIR" in *[\$\`\"\\]*) stop "Its folder, $DATA_DIR, has a \$, a quote or a slash in its name that a command can't hold. Set RB_DATA_DIR to another folder." ;; esac

RB_TMP="$(mktemp -d "${TMPDIR:-/tmp}/rb-install.XXXXXX" 2>&1)" || stop "It can't write in ${TMPDIR:-/tmp}: ${RB_TMP##*: }." "$RB_TMP"
trap 'rm -rf "$RB_TMP"' EXIT

download() {  # URL FILE
  if command -v curl >/dev/null 2>&1; then curl -LsSf "$1" -o "$2"; else wget -qO "$2" "$1"; fi
}

# Bootstrap uv if missing (uv brings its own Python 3.12).
if [ "${RB_NO_UV:-}" != 1 ] && [ -x "$HOME/.local/bin/uv" ]; then export PATH="$PATH:$HOME/.local/bin"; fi
NO_PYTHON="It needs Python 3.10 or newer, with its venv and ensurepip modules. Install that."
UV_SAID=""
if command -v uv >/dev/null 2>&1 || [ "${RB_NO_UV:-}" = 1 ]; then :
elif ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
  NO_PYTHON="It downloads what it needs with curl or wget, and this computer has neither. Install curl (on Ubuntu or Debian: sudo apt install curl)."
else
  NO_PYTHON="It couldn't download uv, which brings the Python it needs, from github.com. Check the internet connection."
  echo "→ Installing uv $UV_VERSION (into ~/.local/bin)"
  UV_SH="$RB_TMP/uv-installer.sh"
  if UV_SAID="$({ download "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-installer.sh" "$UV_SH" \
     && [ "$(sha256_of "$UV_SH")" = "$UV_INSTALLER_SHA256" ] \
     && sh "$UV_SH"; } 2>&1)"; then
    export PATH="$HOME/.local/bin:$PATH"
  else
    echo "  Couldn't install uv; falling back to system Python."
    if [ -n "$UV_SAID" ]; then printf '%s\n' "$UV_SAID" | tail -n 3 | sed 's/^/  /'; fi
  fi
fi

UV_BIN="$(command -v uv 2>/dev/null || true)"
if [ -n "$UV_BIN" ]; then
  UV_SAID="$("$UV_BIN" python install 3.12 2>&1)" || NO_PYTHON="uv could not install the Python it needs: $(printf '%s\n' "$UV_SAID" | tail -n 1 | sed 's/^ *//')"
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
[ -n "$BOOT_PY" ] || stop "$NO_PYTHON" "$UV_SAID"

# If installing from a source checkout directory, build a wheel into $RB_TMP first.
WHEEL="$SRC"
if [ -d "$SRC" ] && [ -f "$SRC/pyproject.toml" ]; then
  echo "→ Building wheel from $SRC"
  if [ -n "$UV_BIN" ]; then set -- "$UV_BIN" build --wheel --out-dir "$RB_TMP" "$SRC"
  else set -- "$BOOT_PY" -m build --wheel --outdir "$RB_TMP" "$SRC"; fi
  SAID="$("$@" 2>&1)" || { echo "$SAID" >&2; stop "Building it from $SRC failed, for the reason above. That needs an internet connection; the installer from the releases page has it built already." "$SAID"; }
  WHEEL="$(ls "$RB_TMP"/research_brain-*.whl | head -n1)"
fi
[ -f "$WHEEL" ] || { echo "Wheel not found: $WHEEL" >&2; exit 2; }

echo "→ Installing into side-by-side slot layout"
HAD="$(cat "$DATA_DIR/app/current.json" 2>/dev/null || true)"
"$BOOT_PY" -c 'import sys
sys.path.insert(0, sys.argv[1])
from research_brain import slots
slots.install(*sys.argv[1:4], "3.12", sys.argv[4] == "1")' "$WHEEL" "$CONSTRAINTS" "$UV_BIN" "${RB_EMBEDDINGS:-0}"

WRAPPER="$BIN_DIR/research-brain"
# versions before 2.9 were put there with `uv tool install`: that copy goes, with its command, which is a link into it
if [ -n "$UV_BIN" ] && [ -d "$("$UV_BIN" tool dir 2>/dev/null)/research-brain" ]; then
  "$UV_BIN" tool uninstall research-brain >/dev/null 2>&1 || true
fi
# the command of another install (another RB_DATA_DIR) is kept: research-brain uninstall gives it back
copy_of() {  # COMMAND: the data folder of the copy that a research-brain command opens; "" for this one's and for one that is gone
  local folder
  folder="$(tr -s / 2>/dev/null <"$1" | sed -n 's|.* APP_DIR="\(/.*\)/app"; fi$|\1|p' || true)"
  if [ "$folder" != "$DATA_DIR" ] && [ -f "$folder/app/current.json" ]; then printf '%s' "$folder"; fi
}
OTHER="$(copy_of "$WRAPPER")"
THIRD="$(copy_of "$BIN_DIR/.research-brain.other")"  # only one command is kept
if [ -z "$OTHER" ] || [ "$THIRD" = "$OTHER" ]; then THIRD=""; fi
if ! SAID="$({ printf '%s\n' '#!/bin/sh' \
    "if [ -n \"\${RB_DATA_DIR:-}\" ]; then APP_DIR=\"\$RB_DATA_DIR/app\"; else APP_DIR=\"$DATA_DIR/app\"; fi" \
    "exec \"$BOOT_PY\" \"\$APP_DIR/bin/shim.py\" \"\$@\"" >"$WRAPPER.new" \
    && chmod 755 "$WRAPPER.new" && { [ -z "$OTHER" ] || mv -f "$WRAPPER" "$BIN_DIR/.research-brain.other"; } \
    && mv -f "$WRAPPER.new" "$WRAPPER"; } 2>&1)"; then
  rm -f "$WRAPPER.new"
  stop "It can't write $WRAPPER: ${SAID##*: }." "$SAID"
fi
if [ -n "$OTHER" ]; then
  echo "  The research-brain command and the app's icon open this copy from now on. The one in $OTHER opens with:"
  echo "    RB_DATA_DIR=\"$OTHER\" research-brain open"
fi
if [ -n "$THIRD" ]; then
  echo "  Uninstalling this copy gives the command back to that one, but no longer to your copy in $THIRD. That copy still opens with:"
  echo "    RB_DATA_DIR=\"$THIRD\" research-brain open"
  echo "  Once your other copies are uninstalled it has no command: run its installer again for one."
fi
TIMER="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/research-brain-backup.service"
if [ -n "$OTHER" ] && grep -qs "^ExecStart=.*/research-brain\"\{0,1\} backup" "$TIMER"; then  # (set up by an earlier version)
  echo "  The nightly backup you set up runs for the copy that has the command: this one, now. To have it back up the one in"
  echo "  $OTHER, first update that one, then run:"
  echo "    RB_DATA_DIR=\"$OTHER\" research-brain backup --schedule"
elif [ -L "${TIMER%/*}/timers.target.wants/research-brain-backup.timer" ] \
    && grep -qsF "$(printf '%s' "$DATA_DIR" | sed 's/%/%%/g')/app/bin/shim.py" "$TIMER"; then  # this copy's, and on: with the Python that is there now
  SAID="$("$WRAPPER" backup --schedule 2>&1)" || SAID="${SAID:-It could not be renewed}"
  case "$SAID" in "Added "*) ;; *) echo "  ! The nightly backup: $SAID" ;; esac
fi
export PATH="$HOME/.local/bin:$PATH"

echo "→ Installed: $("$WRAPPER" --version)"
[ -z "$HAD" ] || echo "  If research brain is open, close its windows: the version from before runs until a few minutes after the last one."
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
