#!/usr/bin/env bash
# Functional test of stand C WITHOUT Docker (local PostgreSQL 16, stations as plain processes):
# checks that the stations, profiling and the load generator with the N2b statistics work.
# Not for measurements (no CPU quotas). Needs: postgresql-16 binaries, node 22, npm.
# Usage: bash scripts/local_test.sh [workdir]      (from standc/)
set -e
STANDC="$(cd "$(dirname "$0")/.." && pwd)"
W=${1:-/tmp/qnmfe_local}; PGBIN=${PGBIN:-/usr/lib/postgresql/16/bin}; export PGPORT=${PGPORT:-55432}
rm -rf "$W"; mkdir -p "$W/pids" "$W/static" "$W/tune"
id -u postgres >/dev/null 2>&1 && SU="su postgres -c" || SU="bash -c"
chown -R postgres "$W" 2>/dev/null || true
$SU "$PGBIN/initdb -D $W/pg -U dean --auth=trust >/dev/null"
$SU "$PGBIN/pg_ctl -D $W/pg -o '-p $PGPORT -c shared_preload_libraries=pg_stat_statements -c pg_stat_statements.track=top -c max_connections=100' -l $W/pg.log start >/dev/null"
sleep 3
createdb -h 127.0.0.1 -p $PGPORT -U dean dean
psql -q -h 127.0.0.1 -p $PGPORT -U dean -d dean -f "$STANDC/db/init.sql" >/dev/null
(cd "$STANDC/station" && [ -d node_modules ] || npm ci --omit=dev --no-audit --no-fund >/dev/null)
export LOCAL=1 PGHOST=127.0.0.1 PGUSER=dean PGPASSWORD=dean PGDATABASE=dean STATIC_DIR=$W/static TUNE_DIR=$W/tune
export CPU_MODE=proc PIDDIR=$W/pids PG_LOCAL=1 CONFIG=$STANDC/config.json
$SU "head -1 $W/pg/postmaster.pid" > $W/pids/db.pid
for r in edge gateway profile schedule grades electives; do
  ROLE=$r node "$STANDC/station/station_c.js" > "$W/$r.log" 2>&1 & echo $! > "$W/pids/$r.pid"
done
until grep -q TUNED "$W/electives.log" 2>/dev/null && grep -q TUNED "$W/edge.log" && grep -q TUNED "$W/gateway.log"; do sleep 1; done; sleep 2
cd "$STANDC"
node profile_c.js ${M:-40} "$W/profile.json"
node loadgen_c.js mfe ${N:-8} 3 ${MEAS:-15} "$W/run.json" A
node stats.js > "$W/stats_now.json"
echo "results: $W"
for r in edge gateway profile schedule grades electives; do kill $(cat $W/pids/$r.pid) 2>/dev/null || true; done
$SU "$PGBIN/pg_ctl -D $W/pg stop >/dev/null"
