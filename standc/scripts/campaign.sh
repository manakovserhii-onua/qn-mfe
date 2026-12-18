#!/usr/bin/env bash
# Full measurement campaign (~2.5 h). Do not use the computer while it runs.
#   Part 1 - repeat of the article's campaign on the emulated testbed (configs A, B, monolith)
#   Part 2 - stand C with real processing: profiling, configs A and B, monolith
# The zip goes to the Windows Desktop. A broken run can be resumed: finished
# measurements (existing JSON files) are skipped when the same folder is given:
#   bash scripts/campaign.sh                 # new campaign
#   bash scripts/campaign.sh ~/qnmfe_campaign_YYYYMMDD_HHMM   # continue
. "$(dirname "$0")/common.sh"
bash "$STANDC/scripts/check.sh" || exit 1
WARM=10; MEAS=60; REPS=3
if [ -n "${1:-}" ]; then RES="$1"; TS=$(basename "$RES" | sed 's/^qnmfe_campaign_//'); else TS=$(date +%Y%m%d_%H%M); RES="$HOME/qnmfe_campaign_$TS"; fi
mkdir -p "$RES/emu/raw" "$RES/emu/raw_mono" "$RES/C/raw" "$RES/C/raw_mono"
sysinfo "$RES/sysinfo_$(date +%H%M).txt"
exec > >(tee -a "$RES/campaign.log") 2>&1
trap 'standc_down; pkill -f "stand/start.js" 2>/dev/null' EXIT
T0=$(date +%s)
elapsed() { echo "[$(( ($(date +%s)-T0)/60 )) хв]"; }

say "Частина 1. Емуляційний стенд $(elapsed)"
cd "$REPO"
for CFG in A:config/system.json B:config/system_B_scaled.json; do
  TAG=${CFG%%:*}; FILE=${CFG#*:}
  node stand/start.js "$FILE" > "$RES/emu/stand_$TAG.log" 2>&1 & SP=$!; sleep 3
  for N in 10 30 50 70 90 110 140; do for r in $(seq 1 $REPS); do
    F="$RES/emu/raw/${TAG}_N${N}_r${r}.json"
    [ -s "$F" ] && continue
    node loadgen/loadgen.js "$FILE" mfe $N $WARM $MEAS "$F"
  done; done
  kill $SP; sleep 3
done
node stand/start.js config/system.json > "$RES/emu/stand_mono.log" 2>&1 & SP=$!; sleep 3
for N in 10 50 90 130; do for r in 1 2; do
  F="$RES/emu/raw_mono/mono_N${N}_r${r}.json"; [ -s "$F" ] && continue
  node loadgen/loadgen.js config/system.json mono $N $WARM $MEAS "$F"
done; done
kill $SP; sleep 3

part2() {
cd "$STANDC"
if [ ! -s "$RES/C/profile_A.json" ]; then rm -rf tune; mkdir -p tune; standc_up A 0 || return 1
else mkdir -p tune; cp "$RES/C/tune_"*.json tune/ 2>/dev/null; standc_up A 1 || return 1; fi
cp tune/*.json "$RES/C/" 2>/dev/null
[ -s "$RES/C/profile_A.json" ] || node profile_c.js 300 "$RES/C/profile_A.json"
LVA=$(node levels.js "$RES/C/profile_A.json" A 2>"$RES/C/levels_A.txt"); echo "рівні A: $LVA" | tee -a "$RES/C/levels_A.txt"
for N in $LVA; do for r in $(seq 1 $REPS); do
  F="$RES/C/raw/CA_N${N}_r${r}.json"; [ -s "$F" ] && continue
  node loadgen_c.js mfe $N $WARM $MEAS "$F" A
done; done
say "Стенд C, монолітний клієнт $(elapsed)"
for x in 0.125 0.625 1.125 1.625; do
  N=$(echo $LVA | awk -v x=$x '{print int($4/0.875*x+0.5)}')
  for r in 1 2; do F="$RES/C/raw_mono/CA_mono_N${N}_r${r}.json"; [ -s "$F" ] && continue
    node loadgen_c.js mono $N $WARM $MEAS "$F" A; done
done
docker stats --no-stream > "$RES/C/docker_stats_A.txt" 2>&1
docker compose logs --no-color > "$RES/C/compose_A.log" 2>&1
say "Стенд C, конфігурація B $(elapsed)"
standc_up B 1 || return 1
[ -s "$RES/C/profile_B.json" ] || node profile_c.js 150 "$RES/C/profile_B.json"
LVB=$(node levels.js "$RES/C/profile_B.json" B 2>"$RES/C/levels_B.txt"); echo "рівні B: $LVB" | tee -a "$RES/C/levels_B.txt"
for N in $LVB; do for r in $(seq 1 $REPS); do
  F="$RES/C/raw/CB_N${N}_r${r}.json"; [ -s "$F" ] && continue
  node loadgen_c.js mfe $N $WARM $MEAS "$F" B
done; done
docker compose logs --no-color > "$RES/C/compose_B.log" 2>&1
}

say "Частина 2. Стенд C $(elapsed)"
if [ "$(nproc)" -lt 8 ]; then echo "Замало потоків процесора для стенда C – частину 2 пропущено."
elif ! part2; then
  (cd "$STANDC" && docker compose logs --no-color > "$RES/C/compose_fail.log" 2>&1)
  echo "Стенд C зупинився з помилкою – журнали збережено; кампанію можна продовжити тією ж командою з текою."
fi
standc_down
sysinfo "$RES/sysinfo_end.txt"

OUT="$(out_dir)/qnmfe_campaign_$TS.zip"
(cd "$(dirname "$RES")" && zip -qr "$OUT" "$(basename "$RES")")
say "Кампанію завершено $(elapsed)"
echo "Надішліть цей файл: $OUT"
