# The whole app in one container, for a free host that runs one container
# (render.yaml uses it). By default: Postgres and one app server on $PORT
# (Render sets it). With APP_SERVERS=2, Caddy spreads fans over two app servers
# and Redis carries each ball between them, the same shape as docker-compose.yml.

# 1. Build the web app
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 2. Caddy, as a single static binary
FROM caddy:2-alpine AS caddy

# 3. Postgres, Redis, the API and the built web app
FROM python:3.12-slim-bookworm
RUN mkdir -p /etc/postgresql-common \
 && echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.conf \
 && apt-get update \
 && apt-get install -y --no-install-recommends postgresql redis-server \
 && rm -rf /var/lib/apt/lists/*
COPY --from=caddy /usr/bin/caddy /usr/bin/caddy
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=web /web/dist ./static
COPY deploy/one-box/Caddyfile deploy/one-box/start.sh ./
RUN python -m compileall -q app \
 && useradd --create-home --uid 1000 user && chmod +x start.sh && chown -R user /app
USER user
ENV HOME=/home/user PORT=10000
# Make the empty database now, so a restart (a deploy, or waking from sleep) only has
# to start Postgres: every second counts on a tenth of a CPU core.
RUN PGBIN="$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)" \
 && "$PGBIN/initdb" -D "$HOME/pgdata" -U postgres --auth=trust -E UTF8 > /dev/null \
 && "$PGBIN/pg_ctl" -D "$HOME/pgdata" -w -o "-c listen_addresses='' -c unix_socket_directories=/tmp" start > /dev/null \
 && "$PGBIN/createdb" -h /tmp -U postgres krikbuzz \
 && "$PGBIN/pg_ctl" -D "$HOME/pgdata" -w -m fast stop > /dev/null
EXPOSE 10000
CMD ["./start.sh"]
