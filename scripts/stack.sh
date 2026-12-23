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
#   stack.sh up   --name <id> --strapi <dir> --bff <dir> --frontend <dir> [--tenant tenant1]
#                 [--main <workspace dir>]     (default: the dir holding the main checkouts)
#   stack.sh up   --name <id> --strapi-only --strapi <app dir> [--plugin <name>=<dir>]... [--main <workspace dir>]
#                 Strapi alone (no BFF, frontend or Redis), for testing a Strapi plugin or the app. <app dir> is the app's main
#                 checkout, or a worktree of it with the app's changes. The app runs from a copy-on-write COPY of the main checkout
#                 under <run>/app (its node_modules, its .env, its plugin clones), so nothing in your checkout is ever written; each
#                 --plugin swaps that plugin's sources for <dir> (a worktree of the plugin's own repo) and rebuilds it. Outbound
#                 integrations are muted (BFF webhook, Pardot/mail keys, form-handler mock on), the database is a copy.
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
NAME="" S_DIR="" B_DIR="" F_DIR="" TENANT="tenant1" MAIN_WS="" STRAPI_ONLY=0
PLUGINS=()
LINKED=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --name) NAME="$2"; shift 2 ;;
    --strapi) S_DIR="$2"; shift 2 ;;
    --bff) B_DIR="$2"; shift 2 ;;
    --frontend) F_DIR="$2"; shift 2 ;;
    --tenant) TENANT="$2"; shift 2 ;;
    --main) MAIN_WS="$2"; shift 2 ;;
    --strapi-only) STRAPI_ONLY=1; shift ;;
    --plugin) [[ "$2" =~ ^[A-Za-z0-9._-]+=.+$ ]] || die "--plugin needs <name>=<dir>" 64; PLUGINS+=("$2"); shift 2 ;;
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
  rm -f "$RUN/strapi.env" "$RUN/bff.env" "$RUN/frontend.env"   # copies of your .env files: needed only while the stack runs
  if [[ -d "$RUN/app" && ! -L "$RUN/app" ]]; then rm -rf "$RUN/app"; fi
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
  local main_strapi="${MAIN_WS:+$MAIN_WS/strapi-be-app}"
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
  case "$TENANT" in tenant1) DOMAIN_NAME="Tenant One" ;; tenant2) DOMAIN_NAME="Tenant Two" ;; esac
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

# The env the muted stack gets on top of a copy of the app's .env: no webhook to your real BFF, no real mail/CRM keys, form handler mocked.
mute_env() {
  local f="$1" key
  set_env "$f" BFF_WEBHOOK_URL "http://127.0.0.1:9/webhook/strapi-tenant"
  set_env "$f" STRAPI_FORM_HANDLER_MOCK "true"
  set_env "$f" STRAPI_TELEMETRY_DISABLED "true"
  for key in $(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=.*/\2/p' "$f" | grep -E 'PARDOT|SENDGRID|SMTP|MAILGUN|TWILIO|SLACK' || true); do
    set_env "$f" "$key" ""
  done
}
# cc <src> <dst>: a copy-on-write clone (APFS), else a plain copy.
cc() { cp -Rc "$1" "$2" 2>/dev/null || cp -R "$1" "$2"; }
# clone_app <main checkout> <dest>: the app as a runnable copy. It skips what Strapi regenerates (.git, .tmp, dist, .strapi, build) and does not copy the
# plugins' node_modules (several GB each): those are linked to the main checkout's, read-only. A plugin under test gets its own real copy later.
clone_app() {
  local src="$1" dst="$2" e name p pname pe
  mkdir -p "$dst/src/plugins"
  for e in "$src"/* "$src"/.[!.]*; do
    [[ -e "$e" || -L "$e" ]] || continue
    name="$(basename "$e")"
    case "$name" in .git|.tmp|dist|.strapi|build|src) continue ;; esac
    cc "$e" "$dst/$name"
  done
  [[ -d "$src/src" ]] || return 0
  for e in "$src"/src/* "$src"/src/.[!.]*; do
    [[ -e "$e" || -L "$e" ]] || continue
    name="$(basename "$e")"; [[ "$name" == plugins ]] && continue
    cc "$e" "$dst/src/$name"
  done
  for p in "$src"/src/plugins/*; do
    [[ -e "$p" || -L "$p" ]] || continue
    pname="$(basename "$p")"
    if [[ -L "$p" ]]; then cc "$p" "$dst/src/plugins/$pname"; continue; fi   # a symlinked plugin stays a link; it is made real if it is the one under test
    mkdir -p "$dst/src/plugins/$pname"
    for pe in "$p"/* "$p"/.[!.]*; do
      [[ -e "$pe" || -L "$pe" ]] || continue
      name="$(basename "$pe")"
      case "$name" in .git) continue ;; node_modules) ln -s "$pe" "$dst/src/plugins/$pname/node_modules" ;; *) cc "$pe" "$dst/src/plugins/$pname/" ;; esac
    done
  done
}
# Strapi limits admin logins to 5 per 5 minutes per address, which a test run exceeds. In the COPY only, switch the limiter off through the environment
# config (config/env/<NODE_ENV>/admin.*), unless the app already has one there: then it is left alone and a run may report "too many logins".
# A TypeScript app loads its config from the compiled dist/, so the override is written in the app's own language and compiled with the rest.
relax_login_limit() {
  local app="$1" envname d ext=js
  envname="$(sed -nE 's/^[[:space:]]*NODE_ENV[[:space:]]*=[[:space:]]*"?([A-Za-z0-9_-]+)"?.*/\1/p' "$app/.env" 2>/dev/null | tail -1)"
  envname="${envname:-development}"; d="$app/config/env/$envname"
  if ls "$d"/admin.* >/dev/null 2>&1; then echo "stack: $d/admin.* already exists, so the admin login limit stays on (5 per 5 minutes)" >&2; return 0; fi
  mkdir -p "$d"
  if [[ -f "$app/tsconfig.json" ]] && ls "$app"/config/*.ts >/dev/null 2>&1; then
    printf '%s\n' "export default () => ({ rateLimit: { enabled: false } });" > "$d/admin.ts"
  else
    printf '%s\n' "module.exports = () => ({ rateLimit: { enabled: false } });" > "$d/admin.js"
  fi
}
do_up_strapi_only() {
  [[ -n "$S_DIR" && -d "$S_DIR" ]] || die "up --strapi-only needs --strapi <the app's main checkout, or a worktree of it>" 64
  S_DIR="$(cd "$S_DIR" && pwd)"
  local main_strapi="${MAIN_WS:+$MAIN_WS/strapi-be-app}"
  [[ -n "$main_strapi" ]] || main_strapi="$(git -C "$S_DIR" worktree list --porcelain | awk '/^worktree /{print substr($0,10); exit}')"
  [[ -d "$main_strapi" ]] || die "cannot find the app's main checkout (pass --main <workspace dir>)" 70
  main_strapi="$(cd "$main_strapi" && pwd)"
  listening "$SP" && die "port $SP is already in use — stop it or set KC_STACK_STRAPI_PORT" 70
  [[ -f "$RUN/strapi.pid" ]] && kill -0 "$(cat "$RUN/strapi.pid")" 2>/dev/null && die "stack '$NAME' is already up — run: stack.sh down --name $NAME" 70
  [[ -f "$main_strapi/.env" ]] || die "no Strapi .env at $main_strapi/.env" 70
  [[ -f "$main_strapi/.tmp/data.db" ]] || die "no Strapi database at $main_strapi/.tmp/data.db" 70
  [[ -d "$main_strapi/node_modules" && -n "$(ls -A "$main_strapi/node_modules" 2>/dev/null)" ]] || die "$main_strapi has no node_modules — install the app's dependencies there first" 70
  local spec pname pdir
  for spec in ${PLUGINS[@]+"${PLUGINS[@]}"}; do
    pdir="${spec#*=}"; [[ -d "$pdir" ]] || die "no such plugin dir: $pdir" 64
  done
  local APP="$RUN/app"
  mkdir -p "$RUN/strapi-db"
  trap 'echo "stack: setup failed — stopping what started" >&2; do_down >/dev/null 2>&1 || true' ERR
  # A copy-on-write clone of the main checkout (APFS: seconds, no extra disk until something changes), so the app runs with its own
  # node_modules, .env and plugin clones while every write lands under $RUN.
  rm -rf "$APP"
  clone_app "$main_strapi" "$APP" || die "could not copy $main_strapi" 70
  relax_login_limit "$APP"
  if [[ "$S_DIR" != "$main_strapi" ]]; then   # a worktree of the app: its sources win; everything gitignored stays from the main checkout
    rsync -a --delete --exclude .git --exclude node_modules --exclude dist --exclude .strapi --exclude build --exclude .tmp \
      --exclude .env --exclude /public/uploads --exclude /src/plugins "$S_DIR/" "$APP/" || die "could not apply the app worktree" 70
    if [[ -f "$S_DIR/package-lock.json" || -f "$main_strapi/package-lock.json" ]] && ! cmp -s "$S_DIR/package-lock.json" "$main_strapi/package-lock.json"; then
      ( cd "$APP" && python3 "$(dirname "$LAUNCH")/npm_secure.py" install ) >"$RUN/app-install.log" 2>&1 || { tail -20 "$RUN/app-install.log" >&2; die "npm install for the app's changed dependencies failed" 70; }
    fi
  fi
  for spec in ${PLUGINS[@]+"${PLUGINS[@]}"}; do
    pname="${spec%%=*}"; pdir="$(cd "${spec#*=}" && pwd)"
    local P="$APP/src/plugins/$pname"
    if [[ -L "$P" ]]; then   # a symlinked plugin would send the overlay into the original: make it a real copy
      local target; target="$(python3 -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "$P")"
      rm "$P"; cc "$target" "$P"
    fi
    mkdir -p "$P"
    if [[ -L "$P/node_modules" ]]; then   # the plugin under test builds and installs in its own copy of node_modules, never the original's
      local nm; nm="$(python3 -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "$P/node_modules")"
      rm "$P/node_modules"; cc "$nm" "$P/node_modules"
    fi
    rsync -a --delete --exclude .git --exclude node_modules --exclude dist "$pdir/" "$P/" || die "could not apply plugin $pname" 70
    if [[ -f "$pdir/package-lock.json" || -f "$main_strapi/src/plugins/$pname/package-lock.json" ]] && ! cmp -s "$pdir/package-lock.json" "$main_strapi/src/plugins/$pname/package-lock.json"; then
      ( cd "$P" && python3 "$(dirname "$LAUNCH")/npm_secure.py" install ) >"$RUN/plugin-$pname-install.log" 2>&1 \
        || { tail -20 "$RUN/plugin-$pname-install.log" >&2; die "npm install for plugin $pname failed" 70; }
    fi
    if grep -q '"build"[[:space:]]*:' "$P/package.json" 2>/dev/null; then
      ( cd "$P" && npm run build ) >"$RUN/plugin-$pname-build.log" 2>&1 || { tail -20 "$RUN/plugin-$pname-build.log" >&2; die "plugin $pname does not build with these changes" 70; }
    fi
    # An app may run the plugin from its published package (node_modules/<package name>), not from src/plugins: then the copy's node_modules entry
    # is pointed at the plugin under test, or Strapi would run the published version and the test would prove nothing about these changes.
    local pkgname; pkgname="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("name",""))' "$P/package.json" 2>/dev/null || true)"
    if [[ -n "$pkgname" && ( -e "$APP/node_modules/$pkgname" || -L "$APP/node_modules/$pkgname" ) ]]; then
      rm -rf "$APP/node_modules/$pkgname"; mkdir -p "$(dirname "$APP/node_modules/$pkgname")"; ln -s "$P" "$APP/node_modules/$pkgname"
      LINKED+=("$pkgname")
      echo "stack: the app installs $pkgname from npm; this stack runs it from the plugin under test instead"
    fi
  done
  cp "$main_strapi/.tmp/data.db" "$RUN/strapi-db/data.db"
  cp "$main_strapi/.env" "$RUN/strapi.env"
  set_env "$RUN/strapi.env" PORT "$SP"
  set_env "$RUN/strapi.env" HOST "127.0.0.1"
  set_env "$RUN/strapi.env" DATABASE_CLIENT sqlite
  set_env "$RUN/strapi.env" DATABASE_FILENAME "$(python3 -c 'import os,sys;print(os.path.relpath(sys.argv[1],sys.argv[2]))' "$RUN/strapi-db/data.db" "$APP")"
  set_env "$RUN/strapi.env" ROUTE_MANAGER_BASE_URL "http://localhost:$SP"
  mute_env "$RUN/strapi.env"
  start strapi "$APP" "$RUN/strapi.env" npm run develop
  wait_ready strapi "http://localhost:$SP/admin" '^(200|30[0-9])$' || die "Strapi did not come up" 69
  trap - ERR
  cat > "$RUN/stack.env" <<EOF
KC_STACK_MODE=strapi-only
KC_STRAPI_URL=http://localhost:$SP
KC_STRAPI_PORT=$SP
KC_BRANCH_STRAPI=$(branch_of "$S_DIR")
KC_APP_DIR=$APP
KC_PLUGINS="${PLUGINS[*]:-}"
KC_PLUGINS_FROM_NPM_REPLACED="${LINKED[*]:-}"
EOF
  echo "stack: '$NAME' up (Strapi only) — http://localhost:$SP/admin, running from a copy at $APP"
  echo "stack: env for the smoke spec: $RUN/stack.env   stop with: stack.sh down --name $NAME"
}
case "$cmd" in
  up) if [[ "$STRAPI_ONLY" == 1 ]]; then do_up_strapi_only; else do_up; fi ;;
  down) do_down ;;
  status) do_status ;;
  *) die "usage: stack.sh up|down|status --name <id> [...]  (see header)" 64 ;;
esac
