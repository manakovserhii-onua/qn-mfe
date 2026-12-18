# Common helpers for the stand C scripts (sourced, not run).
STANDC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO="$(cd "$STANDC/.." && pwd)"
export UID_GID="$(id -u):$(id -g)"
ok()   { printf '  [OK]   %s\n' "$*"; }
warn() { printf '  [УВАГА] %s\n' "$*"; }
fail() { printf '  [ПОМИЛКА] %s\n' "$*"; }
say()  { printf '\n== %s ==\n' "$*"; }

# Where to put the zip for the user: Windows Desktop if we are in WSL, else $HOME.
out_dir() {
  local d=""
  if command -v cmd.exe >/dev/null 2>&1 && command -v wslpath >/dev/null 2>&1; then
    local up; up=$(cmd.exe /c "echo %USERPROFILE%" 2>/dev/null | tr -d '\r')
    [ -n "$up" ] && d="$(wslpath "$up")/Desktop"
    [ -d "$d" ] || d="$(wslpath "$up" 2>/dev/null)"
  fi
  [ -d "$d" ] || d="$HOME"
  echo "$d"
}

sysinfo() {   # $1 = file
  {
    echo "date: $(date -Is)"
    echo "uname: $(uname -a)"
    echo "nproc: $(nproc)"
    lscpu 2>/dev/null
    free -h
    df -h "$HOME" | tail -1
    echo "node: $(node -v 2>/dev/null)"
    docker version --format 'docker: {{.Server.Version}} (client {{.Client.Version}})' 2>/dev/null
    echo "cgroup: $(stat -fc %T /sys/fs/cgroup 2>/dev/null)"
    command -v cmd.exe >/dev/null 2>&1 && echo "windows: $(cmd.exe /c ver 2>/dev/null | tr -d '\r' | tr -s '\n' ' ')"
    command -v wsl.exe >/dev/null 2>&1 && wsl.exe --version 2>/dev/null | tr -d '\0\r'
  } > "$1" 2>&1
}

# Start stand C in config A or B; REUSE=1 keeps the auto-tuned work of the first start.
standc_up() {   # $1 = A|B, $2 = reuse 0|1
  local tag=$1 reuse=${2:-0}
  ( cd "$STANDC"
    if [ "$tag" = B ]; then export ELECTIVES_SERVERS=2 ELECTIVES_CPUS=2; else export ELECTIVES_SERVERS=1 ELECTIVES_CPUS=1; fi
    export REUSE_TUNE=$reuse
    docker compose up -d --build --force-recreate edge gateway profile schedule grades electives db >/dev/null 2>&1 \
      || docker compose up -d --build --force-recreate edge gateway profile schedule grades electives db )
  # wait until every station has tuned and answers
  local t=0
  until curl -sf localhost:7101/health >/dev/null && curl -sf "localhost:7102/api/profile?student=1" \
        -H "authorization: Bearer 1.$(node -e "process.stdout.write(require('crypto').createHmac('sha256','qn-mfe-stand-c').update('1').digest('hex'))")" >/dev/null \
        && [ "$(cd "$STANDC" && docker compose ps --status running -q | wc -l)" -ge 7 ]; do
    sleep 3; t=$((t+3))
    if [ $t -gt 600 ]; then fail "стенд C не запустився за 10 хв"; (cd "$STANDC" && docker compose logs --tail 40); return 1; fi
  done
  for r in profile schedule grades electives; do                 # services answer through the gateway
    until curl -sf "localhost:7102/api/$r?student=1" -H "authorization: Bearer 1.$(node -e "process.stdout.write(require('crypto').createHmac('sha256','qn-mfe-stand-c').update('1').digest('hex'))")" >/dev/null; do
      sleep 3; t=$((t+3)); [ $t -gt 600 ] && { fail "сервіс $r не відповідає"; return 1; }
    done
  done
  sleep 5
  ok "стенд C, конфігурація $tag, запущено"
}
standc_down() { (cd "$STANDC" && docker compose down -v >/dev/null 2>&1); }
