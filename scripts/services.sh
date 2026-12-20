#!/usr/bin/env bash
# Starts the local services: Postgres 16, Redis, Qdrant, S3-compatible object storage and the Inngest
# dev server. Uses Docker Compose when Docker is available; otherwise starts locally installed or
# downloaded binaries under .local/. Safe to run repeatedly: anything already listening is reused.
#
# Local credentials: Postgres runs with trust auth on localhost only, so no password is needed or
# stored. Object storage runs with its built-in local-only defaults.
set -euo pipefail
cd "$(dirname "$0")/.."

LOCAL="$PWD/.local"
mkdir -p "$LOCAL/bin" "$LOCAL/log"
QDRANT_VERSION="1.15.1"
INNGEST_CLI_VERSION="1.58.0"
PG_PORT="${PG_PORT:-5432}"

listening() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

wait_for() { # name port seconds
  for _ in $(seq 1 "$3"); do listening "$2" && return 0; sleep 1; done
  echo "$1 did not start on port $2 (logs in .local/log)" >&2
  return 1
}

as_pg_owner() {
  if [ "$(id -u)" = "0" ]; then runuser -u postgres -- "$@"; else "$@"; fi
}

if [ "${USE_DOCKER:-auto}" != "0" ] && command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  echo "Starting services with Docker Compose"
  if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi
  "${compose[@]}" up -d --wait postgres redis qdrant minio inngest
else
  echo "Docker not available: starting locally installed services"

  # Postgres 16: a project-local cluster with trust auth on localhost.
  if ! listening "$PG_PORT"; then
    pgbin="$(ls -d /usr/lib/postgresql/16/bin 2>/dev/null || true)"
    [ -n "$pgbin" ] || { echo "Postgres 16 is not installed (apt-get install postgresql-16)" >&2; exit 1; }
    # Postgres refuses to run as root, so as root the cluster runs as the postgres user, in a
    # directory that user can reach even when this checkout sits under a root-only path.
    if [ "$(id -u)" = "0" ]; then
      data="/var/tmp/policylens-pg/$(printf '%s' "$PWD" | sha256sum | cut -c1-12)"
      mkdir -p "$data" && chown -R postgres "/var/tmp/policylens-pg" && chmod 700 "$data"
    else
      data="$LOCAL/pgdata"
      mkdir -p "$data"
    fi
    [ -f "$data/PG_VERSION" ] || as_pg_owner "$pgbin/initdb" -D "$data" -U postgres --auth=trust -E UTF8 >/dev/null
    as_pg_owner "$pgbin/pg_ctl" -D "$data" -l "$data/postgres.log" -w \
      -o "-p $PG_PORT -c listen_addresses=127.0.0.1 -k /tmp" start >/dev/null
  fi
  wait_for postgres "$PG_PORT" 30
  psql_admin=(psql -h 127.0.0.1 -p "$PG_PORT" -U postgres -v ON_ERROR_STOP=1 -qtA)
  if [ "$("${psql_admin[@]}" -c "select 1 from pg_roles where rolname='policylens'")" != "1" ]; then
    "${psql_admin[@]}" -c "create role policylens login createdb"
  fi
  for db in policylens policylens_test; do
    if [ "$("${psql_admin[@]}" -c "select 1 from pg_database where datname='$db'")" != "1" ]; then
      "${psql_admin[@]}" -c "create database $db owner policylens"
    fi
  done

  # Redis
  if ! listening 6379; then
    command -v redis-server >/dev/null || { echo "redis-server is not installed (apt-get install redis-server)" >&2; exit 1; }
    redis-server --port 6379 --bind 127.0.0.1 --daemonize yes --save "" --appendonly no \
      --logfile "$LOCAL/log/redis.log" >/dev/null
  fi
  wait_for redis 6379 15

  # Qdrant: official release binary.
  if ! listening 6333; then
    if [ ! -x "$LOCAL/bin/qdrant" ]; then
      curl -fsSL "https://github.com/qdrant/qdrant/releases/download/v${QDRANT_VERSION}/qdrant-x86_64-unknown-linux-gnu.tar.gz" \
        | tar xz -C "$LOCAL/bin" qdrant
    fi
    mkdir -p "$LOCAL/qdrant"
    (cd "$LOCAL/qdrant" && QDRANT__STORAGE__STORAGE_PATH="$LOCAL/qdrant/storage" \
      QDRANT__SERVICE__HOST=127.0.0.1 QDRANT__TELEMETRY_DISABLED=true \
      nohup "$LOCAL/bin/qdrant" >"$LOCAL/log/qdrant.log" 2>&1 &)
  fi
  wait_for qdrant 6333 30

  # Object storage: MinIO when installed, otherwise the moto S3 server (S3-compatible stand-in).
  if ! listening 9000; then
    if command -v minio >/dev/null; then
      mkdir -p "$LOCAL/minio"
      nohup minio server "$LOCAL/minio" --address 127.0.0.1:9000 >"$LOCAL/log/minio.log" 2>&1 &
    else
      nohup uvx --from 'moto[server]==5.1.4' moto_server -H 127.0.0.1 -p 9000 >"$LOCAL/log/s3.log" 2>&1 &
    fi
  fi
  wait_for "object storage" 9000 60

  # Inngest dev server, pointed at the local API.
  if ! listening 8288; then
    nohup npx -y "inngest-cli@${INNGEST_CLI_VERSION}" dev -u http://127.0.0.1:8000/api/inngest --no-discovery \
      >"$LOCAL/log/inngest.log" 2>&1 &
  fi
  wait_for inngest 8288 90
fi

echo "Services up: postgres, redis, qdrant, object storage, inngest"
