#!/usr/bin/env bash
# Check what the dashboard needs (downloads the terminal fonts once), then start it.
#   run.sh                         the hub: list of workspaces, open or stop them (port 8765)
#   run.sh [--check] dir [port]    one workspace on its own
set -u
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
check=0 ws="" port=""
for a in "$@"; do
  case "$a" in
    --check) check=1 ;;
    -h|--help) sed -n '2,4p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *[!0-9]*) ws="$a" ;;
    *) port="$a" ;;
  esac
done
# Terminal fonts (Nerd Font Mono builds), not kept in git: fetched once into assets/fonts.
fonts="$here/assets/fonts"
base="https://raw.githubusercontent.com/ryanoasis/nerd-fonts/refs/heads/master/patched-fonts"
for f in JetBrainsMono/Ligatures/JetBrainsMonoNerdFontMono-Regular.ttf JetBrainsMono/Ligatures/JetBrainsMonoNerdFontMono-Bold.ttf \
         Hack/HackNerdFontMono-Regular.ttf Hack/HackNerdFontMono-Bold.ttf; do
  [ -s "$fonts/${f##*/}" ] && continue
  mkdir -p "$fonts" && echo "downloading ${f##*/}" &&
    curl -fsSL --max-time 120 --retry 2 -o "$fonts/${f##*/}.part" "$base/$f" && mv "$fonts/${f##*/}.part" "$fonts/${f##*/}" ||
    echo "  font download failed (terminals fall back to system fonts): ${f##*/}"
done
if [ -z "$ws" ] && [ "$check" = 0 ]; then
  exec python3 "$here/dashboard.py" --hub
fi
ws="$(cd "${ws:-.}" 2>/dev/null && pwd)" || { echo "no such folder: $ws"; exit 1; }
port="${port:-8765}"
fail=0
ok()   { printf '  \033[32mok\033[0m    %s\n' "$*"; }
warn() { printf '  \033[33mwarn\033[0m  %s\n' "$*"; }
bad()  { printf '  \033[31mfail\033[0m  %s\n' "$*"; fail=1; }

echo "dashboard: $ws on port $port"
if command -v python3 >/dev/null && python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  ok "python $(python3 -c 'import platform; print(platform.python_version())')"
else
  bad "python 3.11+ is needed (tomllib)"
fi
command -v tmux >/dev/null && ok "tmux $(tmux -V | cut -d' ' -f2)" || warn "tmux missing: tabs end when the server restarts"
agents=0
for a in claude opencode pi; do
  if command -v "$a" >/dev/null; then ok "agent $a"; agents=$((agents + 1)); else warn "agent $a not installed"; fi
done
[ "$agents" -gt 0 ] || warn "no coding agent installed: only shell tabs"
if command -v gh >/dev/null; then
  gh auth status >/dev/null 2>&1 && ok "gh logged in" || warn "gh not logged in: run gh auth login (PR block)"
else
  warn "gh missing: no PR block"
fi
command -v git >/dev/null && ok "git" || warn "git missing: no repos block"
engine=""
for e in docker podman; do
  command -v "$e" >/dev/null && "$e" info >/dev/null 2>&1 && { engine="$e"; break; }
done
if [ -n "$engine" ]; then ok "container engine: $engine"
elif command -v docker >/dev/null || command -v podman >/dev/null; then warn "container engine not running: colima start (or podman machine start) for VS Code tabs"
else warn "no docker or podman: no VS Code tabs"; fi
ls "$fonts"/*.ttf >/dev/null 2>&1 && ok "fonts" || warn "terminal fonts missing: check your network and run again"
[ -f "$ws/.dashboard/config.toml" ] && ok "workspace config $ws/.dashboard/config.toml" || warn "no $ws/.dashboard/config.toml: defaults only"
if lsof -ti "tcp:$port" -sTCP:LISTEN >/dev/null 2>&1; then bad "port $port is in use (already running? http://127.0.0.1:$port)"; fi

[ "$fail" = 0 ] || exit 1
[ "$check" = 1 ] && exit 0
cd "$ws" && exec python3 "$here/dashboard.py" "$ws" "$port"
