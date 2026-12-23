#!/usr/bin/env bash
# Link the two skills and the refactor tools. Never replaces a file that is already there.
# Run it again after you move this folder: links that no longer lead anywhere are renewed.
#   ./install.sh            skills -> ~/.claude/skills, tools -> ~/.local/bin
#   ./install.sh --codex    skills -> ~/.codex/skills instead
#   ./install.sh --uninstall [--codex]   remove only the links that point into this folder
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILLS="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills"; BIN="$HOME/.local/bin"; REMOVE=0
for a in "$@"; do case "$a" in
  --codex) SKILLS="${CODEX_HOME:-$HOME/.codex}/skills" ;;
  --uninstall) REMOVE=1 ;;
  -h|--help) sed -n '2,/^set /{/^#/s/^# \{0,1\}//p}' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) echo "unknown option: $a" >&2; exit 2 ;;
esac; done
kept=0
one() {
  local src=$1 dst=$2
  if [ -L "$dst" ] && [ "$(readlink "$dst")" = "$src" ]; then
    if [ "$REMOVE" = 1 ]; then rm "$dst"; echo "removed $dst"; else echo "ok      $dst"; fi; return
  fi
  [ "$REMOVE" = 1 ] && return
  if [ -L "$dst" ] && [ ! -e "$dst" ]; then rm "$dst"; echo "broken  $dst led nowhere, making it again"; fi
  if [ -e "$dst" ]; then echo "KEEP    $dst already exists, not touched"; kept=1; return; fi
  mkdir -p "$(dirname "$dst")"; ln -s "$src" "$dst"; echo "link    $dst"
}
for d in "$HERE"/skills/*/; do one "${d%/}" "$SKILLS/$(basename "$d")"; done
echo "== A. scripts -> $BIN"
for f in "$HERE"/scripts/*.py "$HERE"/scripts/refactor/*; do
  case "$(basename "$f")" in __pycache__|*.example.tsv|*.md) continue ;; esac
  one "$f" "$BIN/$(basename "$f")"
done
[ "$REMOVE" = 1 ] && exit 0
case ":$PATH:" in *":$BIN:"*) ;; *) echo "note    $BIN is not on PATH" ;; esac
[ "$kept" = 1 ] && echo "note    a KEEP line means something else already uses that name; the skill may use the older copy"
"$BIN/refactor-run" --which || true
