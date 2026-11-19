#!/usr/bin/env bash
# stack.sh — start/stop an ISOLATED local test stack (Strapi → BFF → tenant frontend)
# from the PR worktrees, for the QA lane. It never touches your running servers, your
# Strapi database, or your Redis:
#   • its own ports (Strapi 1338, BFF 8081, frontend 3101, Redis 6390 by default)
#   • a COPY of your Strapi SQLite DB (and uploads), so PR migrations run on the copy
#   • a throwaway redis-server (the BFF's cache keys aren't namespaced per instance)
#   • per-service env files under <run>/ (copies of yours, rewritten so each service points
#     at the stack's next one), exported into each service. Your .env files are never modified.
#
#   stack.sh up   --name <id> --strapi <dir> --bff <dir> --frontend <dir> [--tenant aplus]
#                 [--main <workspace dir>]     (default: the dir holding the main checkouts)
#   stack.sh down --name <id>                  stop everything `up` started; keeps logs
#   stack.sh status --name <id>
#
# <dir> is a PR worktree, or the main checkout for a layer the ticket didn't change.
# up prints the URLs and writes <run>/stack.env for the e2e spec (KC_FRONTEND_URL,
# KC_STRAPI_URL, KC_BRANCH_*). Run dir: ~/.kiro/kiro-commander/stacks/<id>/.
# Ports: KC_STACK_STRAPI_PORT / KC_STACK_BFF_PORT / KC_STACK_FE_PORT / KC_STACK_REDIS_PORT.
# Readiness timeout per service: KC_STACK_TIMEOUT (default 600s; Strapi's first boot
# builds the admin panel).
#
# Exit: 0 ok · 64 usage · 69 a service never became ready (see <run>/*.log) · 70 setup failed
# Works on macOS /bin/bash 3.2. stdlib tools only (python3, lsof, curl, git, redis-server).
set -euo pipefail

die() { echo "stack: $1" >&2; exit "${2:-70}"; }
cmd="${1:-}"; shift || true
NAME="" S_DIR="" B_DIR="" F_DIR="" TENANT="aplus" MAIN_WS=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --name) NAME="$2"; shift 2 ;;
    --strapi) S_DIR="$2"; shift 2 ;;
    --bff) B_DIR="$2"; shift 2 ;;
    --frontend) F_DIR="$2"; shift 2 ;;
    --tenant) TENANT="$2"; shift 2 ;;
    --main) MAIN_WS="$2"; shift 2 ;;
    *) die "unknown arg $1" 64 ;;
  esac
done
[[ -n "$NAME" && "$NAME" =~ ^[A-Za-z0-9._-]+$ ]] || die "--name <id> is required (letters, digits, . _ -)" 64

HOME_DIR="${KIRO_COMMANDER_HOME:-$HOME/.kiro/kiro-commander}"
RUN="$HOME_DIR/stacks/$NAME"
SP="${KC_STACK_STRAPI_PORT:-1338}" BP="${KC_STACK_BFF_PORT:-8081}"
FP="${KC_STACK_FE_PORT:-3101}" RP="${KC_STACK_REDIS_PORT:-6390}"
TIMEOUT="${KC_STACK_TIMEOUT:-600}"
LAUNCH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/stack_launch.py"

listening() { lsof -nP -iTCP:"$1" -sTCP:LISTEN -t >/dev/null 2>&1; }

# set_env <file> <KEY> <VALUE> : replace KEY=… or append it (values never printed)
set_env() {
  python3 - "$1" "$2" "$3" <<'PY'
import sys, re
from pathlib import Path
p, key, val = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
lines = p.read_text().splitlines() if p.exists() else []
pat = re.compile(rf"^\s*(export\s+)?{re.escape(key)}\s*=")
out, done = [], False
for l in lines:
    if pat.match(l):
        if not done: out.append(f"{key}={val}"); done = True
        continue
    out.append(l)
if not done: out.append(f"{key}={val}")
p.write_text("\n".join(out) + "\n")
PY
}

# start <label> <dir> <envfile|-> <command...> : background it in its own session (so
# `down` can kill the whole group), exporting the env file's KEY=VALUE lines into it.
# Values travel through the environment, never argv, so they don't show up in `ps`.
start() {
  local label="$1" dir="$2" envfile="$3"; shift 3
  ( cd "$dir" && exec python3 "$LAUNCH" "$envfile" "$@" ) >"$RUN/$label.log" 2>&1 &
  echo $! > "$RUN/$label.pid"
}

wait_ready() { # wait_ready <label> <url> <ok-codes regex>
  local label="$1" url="$2" ok="$3" waited=0 code
  while (( waited < TIMEOUT )); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url" || true)"
    [[ "$code" =~ $ok ]] && { echo "stack: $label ready ($code) after ${waited}s"; return 0; }
    if ! kill -0 "$(cat "$RUN/$label.pid")" 2>/dev/null; then
      echo "stack: $label exited — last log lines:" >&2; tail -20 "$RUN/$label.log" >&2; return 1
    fi
    sleep 3; waited=$((waited + 3))
  done
  echo "stack: $label not ready after ${TIMEOUT}s — see $RUN/$label.log" >&2; return 1
}

branch_of() { git -C "$1" branch --show-current 2>/dev/null || true; }

do_down() {
  [[ -d "$RUN" ]] || { echo "stack: nothing to stop for '$NAME'"; return 0; }
  local f pid
  for f in "$RUN"/*.pid; do
    [[ -e "$f" ]] || continue
    pid="$(cat "$f")"
    if kill -0 "$pid" 2>/dev/null; then
      kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
      for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
      kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
    fi
    rm -f "$f"
  done
  rm -rf "$RUN/strapi-db" "$RUN/redis"
  echo "stack: '$NAME' stopped (logs kept in $RUN)"
}

do_status() {
  local p label
  for label in redis strapi bff frontend; do
    p="$RUN/$label.pid"
    if [[ -f "$p" ]] && kill -0 "$(cat "$p")" 2>/dev/null; then echo "  $label: running (pid $(cat "$p"))"; else echo "  $label: down"; fi
  done
  [[ -f "$RUN/stack.env" ]] && sed 's/^/  /' "$RUN/stack.env"
}

do_up() {
  [[ -n "$S_DIR" && -n "$B_DIR" && -n "$F_DIR" ]] || die "up needs --strapi, --bff and --frontend dirs" 64
  local d; for d in "$S_DIR" "$B_DIR" "$F_DIR"; do [[ -d "$d" ]] || die "no such dir: $d" 64; done
  S_DIR="$(cd "$S_DIR" && pwd)"; B_DIR="$(cd "$B_DIR" && pwd)"; F_DIR="$(cd "$F_DIR" && pwd)"
  local main_strapi="${MAIN_WS:+$MAIN_WS/strapi-mt-be-app}"
  [[ -n "$main_strapi" ]] || main_strapi="$(git -C "$S_DIR" worktree list --porcelain | awk '/^worktree /{print substr($0,10); exit}')"
  local main_bff;   main_bff="$(git -C "$B_DIR" worktree list --porcelain | awk '/^worktree /{print substr($0,10); exit}')"
  local main_fe;    main_fe="$(git -C "$F_DIR" worktree list --porcelain | awk '/^worktree /{print substr($0,10); exit}')"

  # Preflight — refuse rather than half-start.
  local p; for p in "$SP" "$BP" "$FP" "$RP"; do listening "$p" && die "port $p is already in use — stop it or set KC_STACK_*_PORT" 70; done
  [[ -f "$RUN/strapi.pid" ]] && kill -0 "$(cat "$RUN/strapi.pid")" 2>/dev/null && die "stack '$NAME' is already up — run: stack.sh down --name $NAME" 70
  command -v redis-server >/dev/null || die "redis-server not found (brew install redis)" 70
  [[ -f "$main_strapi/.env" ]] || die "no Strapi .env at $main_strapi/.env" 70
  [[ -f "$main_strapi/.tmp/data.db" ]] || die "no Strapi database at $main_strapi/.tmp/data.db" 70
  [[ -f "$main_bff/.env" ]] || die "no BFF .env at $main_bff/.env" 70
  [[ -f "$main_fe/.env" ]] || die "no frontend .env at $main_fe/.env" 70
  for d in "$S_DIR" "$F_DIR"; do
    [[ -d "$d/node_modules" && -n "$(ls -A "$d/node_modules" 2>/dev/null)" ]] \
      || die "$d has no node_modules — install deps there first (python3 ~/.kiro/skills/kiro-commander/scripts/npm_secure.py install; frontends need the token saved with `kc env`)" 70
  done

  mkdir -p "$RUN/strapi-db" "$RUN/redis"
  trap 'echo "stack: setup failed — stopping what started" >&2; do_down >/dev/null 2>&1 || true' ERR

  # Redis: throwaway, no persistence.
  start redis "$RUN/redis" - redis-server --port "$RP" --save '' --appendonly no --dir "$RUN/redis"
  local i; for i in $(seq 1 20); do redis-cli -p "$RP" ping >/dev/null 2>&1 && break; sleep 0.5; done
  redis-cli -p "$RP" ping >/dev/null 2>&1 || { tail -5 "$RUN/redis.log" >&2; die "redis on :$RP never answered" 69; }

  # Strapi: copied DB + uploads, env pointed at the stack.
  cp "$main_strapi/.tmp/data.db" "$RUN/strapi-db/data.db"
  if [[ "$S_DIR" != "$main_strapi" && -d "$main_strapi/public/uploads" ]]; then
    mkdir -p "$S_DIR/public"; rm -rf "$S_DIR/public/uploads"
    cp -Rc "$main_strapi/public/uploads" "$S_DIR/public/uploads" 2>/dev/null || cp -R "$main_strapi/public/uploads" "$S_DIR/public/uploads"
  fi
  cp "$main_strapi/.env" "$RUN/strapi.env"
  set_env "$RUN/strapi.env" PORT "$SP"
  set_env "$RUN/strapi.env" HOST "127.0.0.1"
  set_env "$RUN/strapi.env" DATABASE_CLIENT sqlite
  # database.ts joins DATABASE_FILENAME onto the app root, so make it relative to that.
  set_env "$RUN/strapi.env" DATABASE_FILENAME "$(python3 -c 'import os,sys;print(os.path.relpath(sys.argv[1],sys.argv[2]))' "$RUN/strapi-db/data.db" "$S_DIR")"
  set_env "$RUN/strapi.env" ROUTE_MANAGER_BASE_URL "http://localhost:$SP"
  set_env "$RUN/strapi.env" BFF_WEBHOOK_URL "http://localhost:$BP/webhook/strapi-tenant"
  set_env "$RUN/strapi.env" STRAPI_PREVIEW_ALLOWED_ORIGINS "http://localhost:$FP"
  # Strapi's dotenv never overrides exported env, so exporting the whole file wins over ./.env.
  start strapi "$S_DIR" "$RUN/strapi.env" npm run develop
  wait_ready strapi "http://localhost:$SP/admin" '^(200|30[0-9])$' || die "Strapi did not come up" 69

  # BFF: env pointed at stack Strapi + stack Redis. viper reads .env from cwd; env vars win.
  cp "$main_bff/.env" "$RUN/bff.env"
  set_env "$RUN/bff.env" PORT "$BP"
  set_env "$RUN/bff.env" STRAPI_TENANT_URL "http://localhost:$SP"
  set_env "$RUN/bff.env" REDIS_URL "localhost:$RP"
  set_env "$RUN/bff.env" CORS_ORIGINS "http://localhost:$FP"
  # viper reads ./.env but AutomaticEnv makes exported values win; a worktree has no .env.
  ( cd "$B_DIR" && make schema >"$RUN/bff-build.log" 2>&1 && go build -o "$RUN/bff-bin" ./cmd/server >>"$RUN/bff-build.log" 2>&1 ) \
    || { tail -20 "$RUN/bff-build.log" >&2; die "BFF build failed" 70; }
  start bff "$B_DIR" "$RUN/bff.env" "$RUN/bff-bin"
  wait_ready bff "http://localhost:$BP/health" '^(200|404)$' || die "BFF did not come up" 69

  # Frontend: env pointed at stack BFF. Next reads ./.env* but never overrides exported env.
  cp "$main_fe/.env" "$RUN/frontend.env"
  set_env "$RUN/frontend.env" NEXT_PUBLIC_GRAPHQL_URL "http://localhost:$BP/graphql"
  set_env "$RUN/frontend.env" NEXT_PUBLIC_SITE_URL "http://localhost:$FP"
  set_env "$RUN/frontend.env" TENANT_CODE "$TENANT"
  start frontend "$F_DIR" "$RUN/frontend.env" npx next dev --port "$FP"
  wait_ready frontend "http://localhost:$FP/" '^(200|30[0-9]|404)$' || die "frontend did not come up" 69

  trap - ERR
  # Resolved before the heredoc: bash 3.2 mis-parses a `case` inside $(...) in a heredoc.
  local DOMAIN_NAME="$TENANT"
  case "$TENANT" in aplus) DOMAIN_NAME="Advisors Plus" ;; primax) DOMAIN_NAME="Primax" ;; esac
  cat > "$RUN/stack.env" <<EOF
KC_STRAPI_URL=http://localhost:$SP
KC_BFF_URL=http://localhost:$BP
KC_FRONTEND_URL=http://localhost:$FP
KC_STRAPI_PORT=$SP
KC_BFF_PORT=$BP
KC_FE_PORT=$FP
KC_BRANCH_STRAPI=$(branch_of "$S_DIR")
KC_BRANCH_BFF=$(branch_of "$B_DIR")
KC_BRANCH_FRONTEND=$(branch_of "$F_DIR")
KC_TENANT_DOMAIN=$TENANT
KC_TENANT_DOMAIN_NAME="$DOMAIN_NAME"
EOF
  echo "stack: '$NAME' up — Strapi http://localhost:$SP/admin · BFF http://localhost:$BP · frontend http://localhost:$FP"
  echo "stack: env for the e2e spec: $RUN/stack.env   stop with: stack.sh down --name $NAME"
}

case "$cmd" in
  up) do_up ;;
  down) do_down ;;
  status) do_status ;;
  *) die "usage: stack.sh up|down|status --name <id> [...]  (see header)" 64 ;;
esac
