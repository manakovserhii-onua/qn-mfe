#!/usr/bin/env bash
# Trial run (~15 min): builds stand C, profiles it briefly and makes five short runs
# (stand C and the emulated testbed, one of them with constant service times - N2b).
# Also checks the N2b statistics (event loops, pg_stat_statements). The zip goes to the Windows Desktop.
# Run:  bash scripts/trial.sh
. "$(dirname "$0")/common.sh"
bash "$STANDC/scripts/check.sh" || exit 1
TS=$(date +%Y%m%d_%H%M); RES="$HOME/qnmfe_trial_$TS"; mkdir -p "$RES/emu" "$RES/C"
sysinfo "$RES/sysinfo.txt"
exec > >(tee "$RES/trial.log") 2>&1
trap 'standc_down; pkill -f "stand/start.js" 2>/dev/null' EXIT

say "1/3 Емуляційний стенд (як у статті): два короткі прогони"
cd "$REPO"
node stand/start.js config/system.json > "$RES/emu/stand.log" 2>&1 & SP=$!; sleep 3
node loadgen/loadgen.js config/system.json mfe 10 5 20 "$RES/emu/A_N10.json"
node loadgen/loadgen.js config/system.json mfe 70 5 20 "$RES/emu/A_N70.json"
kill $SP; sleep 2
node stand/start.js config/n2b/A_cs0.json > "$RES/emu/stand_cs0.log" 2>&1 & SP=$!; sleep 3      # N2b: constant service
node loadgen/loadgen.js config/n2b/A_cs0.json mfe 70 5 20 "$RES/emu/A_cs0_N70.json"
kill $SP; sleep 2

if [ "$(nproc)" -lt 8 ]; then echo "Замало потоків для стенда C – його пропущено."; else
say "2/3 Стенд C: збирання і запуск (перший раз 3-10 хв)"
cd "$STANDC"; rm -rf tune; mkdir -p tune
if ! standc_up A 0; then
  docker compose logs --no-color > "$RES/C/compose.log" 2>&1
  echo "Стенд C не запустився – журнали збережено, zip однаково буде створено."
else
cp tune/*.json "$RES/C/" 2>/dev/null
node stats.js > "$RES/C/stats_check.json" 2>&1 && echo "статистика станцій N2b: є" || echo "статистика станцій N2b: ПОМИЛКА (див. stats_check.json)"
say "Профілювання (коротке)"
node profile_c.js 60 "$RES/C/profile_A.json"
LV=$(node levels.js "$RES/C/profile_A.json" A 2>"$RES/C/levels_A.txt"); cat "$RES/C/levels_A.txt"; echo "рівні N: $LV" | tee -a "$RES/C/levels_A.txt"
NMID=$(echo $LV | awk '{print $4}')
say "3/3 Стенд C: два короткі прогони"
node loadgen_c.js mfe 10 5 20 "$RES/C/CA_N10.json" A
node loadgen_c.js mfe "$NMID" 5 20 "$RES/C/CA_N${NMID}.json" A
docker stats --no-stream > "$RES/C/docker_stats.txt" 2>&1
docker compose logs --no-color > "$RES/C/compose.log" 2>&1
fi
standc_down
fi

OUT="$(out_dir)/qnmfe_trial_$TS.zip"
(cd "$HOME" && zip -qr "$OUT" "qnmfe_trial_$TS")
say "Готово"
echo "Надішліть цей файл: $OUT"
