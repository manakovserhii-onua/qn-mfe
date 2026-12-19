#!/usr/bin/env bash
# Quick check (~5-8 min) of the N2b statistics of stand C in Docker: every Node.js station
# answers /stats from the host, pg_stat_statements works, profiling and a short load run
# record ELU, main-thread CPU and per-request service times of ALL stations.
# Run:  bash scripts/check_stats.sh      The zip goes to the Windows Desktop.
. "$(dirname "$0")/common.sh"
TS=$(date +%Y%m%d_%H%M); RES="$HOME/qnmfe_checkstats_$TS"; mkdir -p "$RES"
exec > >(tee "$RES/check.log") 2>&1
trap 'standc_down' EXIT
cd "$STANDC"; rm -rf tune; mkdir -p tune
say "Запуск стенда C (конфігурація A)"
standc_up A 0 || { docker compose logs --no-color > "$RES/compose.log" 2>&1; exit 1; }
say "1/3 Статистика станцій"
node stats.js > "$RES/stats.json" && ok "усі станції і PostgreSQL віддають статистику" || fail "див. повідомлення вище"
say "2/3 Коротке профілювання"
node profile_c.js 20 "$RES/profile.json"
say "3/3 Короткий прогін навантаження"
node loadgen_c.js mfe 20 5 15 "$RES/run.json" A
node -e '
const [pf, rf] = process.argv.slice(-2), p = require(pf), r = require(rf); let bad = 0;
for (const s of ["profile","schedule","grades","electives"]) {
  const q = p.requests[s === "profile" ? "profile" : s + ".api"];
  const k = Object.keys(q.service).find(x => x.startsWith(s + ":") && !x.includes("down"));
  const t = k && q.service[k];
  console.log(`  профіль ${s}: ` + (t ? `час ${t.mean.toFixed(2)} мс, cs2 ${t.cs2.toFixed(3)}, ELU ${q.demand_elu_ms[s].toFixed(2)} мс` : "НЕМАЄ")); if (!t) bad++;
}
for (const [s, v] of Object.entries(r.stations)) {
  if (s === "db") { const n = Object.keys(v.queries || {}).length; console.log(`  прогін db: запитів у pg_stat_statements ${n}`); if (n < 4) bad++; continue; }
  const ok = v.D_elu_ms != null && v.D_main_thread_ms != null && Object.keys(v.service || {}).length > 0;
  console.log(`  прогін ${s}: D_cpu ${v.D_ms.toFixed(2)}, D_elu ${v.D_elu_ms?.toFixed(2)}, D_main ${v.D_main_thread_ms?.toFixed(2)} мс` + (ok ? "" : "  НЕМАЄ")); if (!ok) bad++;
}
console.log(bad ? "\n  [ПОМИЛКА] статистика неповна" : "\n  [OK] статистика N2b повна"); process.exit(bad ? 1 : 0);
' "$RES/profile.json" "$RES/run.json"
docker compose logs --no-color > "$RES/compose.log" 2>&1
standc_down; trap - EXIT
OUT="$(out_dir)/qnmfe_checkstats_$TS.zip"
(cd "$HOME" && zip -qr "$OUT" "qnmfe_checkstats_$TS")
say "Готово"; echo "Надішліть цей файл: $OUT"
