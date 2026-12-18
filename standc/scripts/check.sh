#!/usr/bin/env bash
# Checks that this machine is ready for the measurements and prints a summary.
# Run:  bash scripts/check.sh
. "$(dirname "$0")/common.sh"
BAD=0
say "Перевірка комп'ютера"
grep -qi microsoft /proc/version && ok "WSL: $(grep -o 'WSL[0-9]*' /proc/version | head -1 || echo WSL)" || warn "це не WSL (теж можна, якщо Linux)"
[ "$(ps -p 1 -o comm=)" = systemd ] && ok "systemd увімкнено" || warn "systemd вимкнено (якщо Docker нижче працює – не страшно)"
NV=$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)
[ "$NV" -ge 22 ] && ok "Node.js $(node -v)" || { fail "потрібен Node.js 22 (scripts/setup.sh)"; BAD=1; }
if docker ps >/dev/null 2>&1; then ok "Docker працює ($(docker version --format '{{.Server.Version}}'))"
else fail "Docker недоступний: перезапустіть WSL (wsl --shutdown) після setup.sh"; BAD=1; fi
T=$(nproc); CORES=$(lscpu -p=CORE 2>/dev/null | grep -v '^#' | sort -u | wc -l)
MODEL=$(lscpu | sed -n 's/^Model name:[ \t]*//p' | head -1)
echo "  Процесор: $MODEL; потоків у WSL: $T; фізичних ядер: $CORES"
if [ "$T" -ge 12 ] && [ "$CORES" -ge 6 ]; then ok "процесора достатньо для стенда C"
elif [ "$T" -ge 8 ]; then warn "процесора впритул: стенд C можливий, але висока частина рівнів навантаження буде менш точною"
else fail "для стенда C замало потоків ($T, потрібно щонайменше 8); буде виконано лише повтор емуляційного стенда"; fi
MEM=$(free -g | awk '/^Mem:/{print $2}')
[ "$MEM" -ge 6 ] && ok "пам'ять WSL: ${MEM} ГБ" || warn "пам'яті WSL мало (${MEM} ГБ); див. інструкцію, п. про .wslconfig"
FREE=$(df -BG --output=avail "$HOME" | tail -1 | tr -dc 0-9)
[ "$FREE" -ge 10 ] && ok "вільно на диску: ${FREE} ГБ" || { fail "замало місця на диску (${FREE} ГБ, потрібно 10)"; BAD=1; }
[ "$(stat -fc %T /sys/fs/cgroup)" = cgroup2fs ] && ok "cgroup v2" || warn "cgroup v1 (працюватиме, але повідомте про це)"
BUSY=$(ss -ltn 2>/dev/null | awk '{print $4}' | grep -E ':(70(0[1-9]|1[0-9]|20)|71(0[1-9]|1[0-9]|20))$' || true)
[ -z "$BUSY" ] && ok "порти 7001-7020, 7101-7120 вільні" || { fail "зайняті порти: $BUSY"; BAD=1; }
curl -sfI https://registry.npmjs.org >/dev/null && ok "Інтернет є (потрібен лише для збирання)" || warn "немає доступу до registry.npmjs.org"
L=$(cut -d' ' -f1 /proc/loadavg); echo "  Поточне навантаження (load average): $L – має бути близьким до 0, закрийте інші програми"
echo
[ $BAD -eq 0 ] && echo "Можна запускати пробний прогін:  bash scripts/trial.sh" || echo "Спершу виправте позначене [ПОМИЛКА]."
exit $BAD
