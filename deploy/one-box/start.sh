#!/usr/bin/env bash
# Runs the whole app in one container, for a free host.
#   APP_SERVERS=1 (default): Postgres and one app server on $PORT. Fits 0.1 CPU / 512 MB.
#   APP_SERVERS=2: adds Redis and Caddy, which spreads fans over two app servers.
# The database lives in the container: a restart begins a fresh demo match.
set -euo pipefail
HOME="${HOME:-/home/user}"
APP_DIR="${APP_DIR:-/app}"
DATA="$HOME/pgdata"
PGBIN="$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)"

if [ ! -s "$DATA/PG_VERSION" ]; then
  "$PGBIN/initdb" -D "$DATA" -U postgres --auth=trust -E UTF8 > /dev/null
fi
# Unix socket only: nothing outside the container can reach the database.
"$PGBIN/pg_ctl" -D "$DATA" -w -l "$HOME/postgres.log" \
  -o "-c listen_addresses='' -c unix_socket_directories=/tmp -c shared_buffers=32MB -c max_connections=30" start
"$PGBIN/psql" -h /tmp -U postgres -tAc "select 1 from pg_database where datname = 'krikbuzz'" | grep -q 1 \
  || "$PGBIN/createdb" -h /tmp -U postgres krikbuzz
export DATABASE_URL="postgresql://postgres@/krikbuzz?host=/tmp"
# A free host has a tenth of a CPU core: few database connections, one hashing thread.
export DB_POOL_MAX="${DB_POOL_MAX:-6}" HASH_THREADS="${HASH_THREADS:-1}"
export APP_ENV=production STATIC_DIR="$APP_DIR/static" PORT="${PORT:-10000}"
# Keep the last 40 matches (about 7 hours), so the always-live match cannot fill the disk.
export KEEP_RUNS="${KEEP_RUNS:-40}"
# Render sets RENDER_EXTERNAL_URL. Visiting it every 5 minutes keeps the free service
# awake, so the demo match never stops (Render sleeps after 15 quiet minutes).
export KEEP_AWAKE_URL="${KEEP_AWAKE_URL:-${RENDER_EXTERNAL_URL:-}}"
# Both app servers must sign tokens with the same secret.
export JWT_SECRET="${JWT_SECRET:-$(python -c 'import secrets; print(secrets.token_urlsafe(48))')}"
# The demo's admin login is public on purpose: the README lists it so reviewers
# can test the admin-only /simulate. Set ADMIN_PASSWORD on the host to change it.
export ADMIN_PASSWORD="${ADMIN_PASSWORD:-krikbuzz-demo-admin}"

app_server() {  # keep one app server running; start it again if it stops
  while true; do
    INSTANCE_ID="$1" python -m uvicorn app.main:app --host "$2" --port "$3" \
      --ws-per-message-deflate false --proxy-headers --forwarded-allow-ips '*' --log-level warning || true
    echo "$1 stopped; starting it again in 2 s" >&2
    sleep 2
  done
}
cd "$APP_DIR"
if [ "${APP_SERVERS:-1}" = "1" ]; then
  app_server api-1 0.0.0.0 "$PORT"   # runs until the container stops
fi
redis-server --bind 127.0.0.1 --port 6379 --save "" --appendonly no --daemonize yes --logfile "$HOME/redis.log"
export REDIS_URL="redis://127.0.0.1:6379/0"
app_server api-1 127.0.0.1 8001 &
app_server api-2 127.0.0.1 8002 &
exec caddy run --config "$APP_DIR/Caddyfile" --adapter caddyfile
