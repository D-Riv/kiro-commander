#!/usr/bin/env bash
# Offline test of scripts/stack.sh. Fake `npm`, `npx` and `make`/`go` stand in for Strapi,
# Next and the Go build: each one starts a tiny HTTP server on the port it was given and
# records the environment it saw. No real service, no network; a throwaway registry.
#   bash tests/stack.test.sh
set -uo pipefail

PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; [ -n "${KC_TEST_KEEP:-}" ] && echo "keeping $T" || trap 'bash "$PACK/scripts/stack.sh" down --name t1 >/dev/null 2>&1; rm -rf "$T"' EXIT
export KIRO_COMMANDER_HOME="$T/home"
export KC_STACK_STRAPI_PORT=17338 KC_STACK_BFF_PORT=17081 KC_STACK_FE_PORT=17101 KC_STACK_REDIS_PORT=17390 KC_STACK_TIMEOUT=30
fails=0
ok()  { echo "  ok   $1"; }
bad() { echo "  FAIL $1"; fails=$((fails + 1)); }
check() { local d="$1"; shift; if "$@"; then ok "$d"; else bad "$d"; fi; }
up_ports() { local p; for p in 17338 17081 17101 17390; do lsof -nP -iTCP:$p -sTCP:LISTEN -t >/dev/null 2>&1 && echo $p; done; }

# ---- fake toolchain -------------------------------------------------------------
mkdir -p "$T/bin"
cat > "$T/bin/fakesrv.py" <<'PY'
import http.server, json, os, sys
port, label = int(sys.argv[1]), sys.argv[2]
keys = ["PORT","HOST","DATABASE_FILENAME","ROUTE_MANAGER_BASE_URL","BFF_WEBHOOK_URL","STRAPI_TENANT_URL",
        "REDIS_URL","CORS_ORIGINS","NEXT_PUBLIC_GRAPHQL_URL","NEXT_PUBLIC_SITE_URL","TENANT_CODE","SECRET_X"]
json.dump({k: os.environ.get(k) for k in keys} | {"cwd": os.getcwd()}, open(os.path.join(os.environ["KC_T"], f"seen-{label}.json"), "w"))
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
PY
cat > "$T/bin/npm" <<'SH'
#!/usr/bin/env bash
[ "$1 $2" = "run develop" ] || { echo "fake npm: $*" >&2; exit 1; }
# Like the real `npm run develop`: a parent that forks the server and stays alive.
python3 "$KC_T/bin/fakesrv.py" "$PORT" strapi &
wait
SH
cat > "$T/bin/npx" <<'SH'
#!/usr/bin/env bash
# npx next dev --port <p>
exec python3 "$KC_T/bin/fakesrv.py" "$4" frontend
SH
cat > "$T/bin/make" <<'SH'
#!/usr/bin/env bash
[ "$1" = schema ] && exit 0; echo "fake make: $*" >&2; exit 1
SH
cat > "$T/bin/go" <<'SH'
#!/usr/bin/env bash
# go build -o <out> ./cmd/server
out="$3"; printf '#!/usr/bin/env bash\nexec python3 "$KC_T/bin/fakesrv.py" "$PORT" bff\n' > "$out"; chmod +x "$out"
SH
chmod +x "$T/bin/"*; export PATH="$T/bin:$PATH" KC_T="$T"

# ---- fake workspace: main checkouts + one PR worktree per repo --------------------
mk() { # mk <name> <envfile body>
  git init -q -b dev "$T/ws/$1"; printf '%b' "$2" > "$T/ws/$1/.env"
  git -C "$T/ws/$1" -c user.email=t@t -c user.name=t commit -q --allow-empty -m init
  git -C "$T/ws/$1" worktree add -q -b "feature-x-dr" "$T/wt/$1" dev
}
mk strapi-mt-be-app 'PORT=1337\nHOST=0.0.0.0\nROUTE_MANAGER_BASE_URL=http://localhost:1337\nBFF_WEBHOOK_URL=http://localhost:8080/webhook/strapi-tenant\nSECRET_X="s3cr3t value"\n'
mk bff-api-layer    'PORT=8080\nSTRAPI_TENANT_URL=http://localhost:1337\nREDIS_URL=localhost:6379\nCORS_ORIGINS=http://localhost:3001\nSECRET_X=bffsecret\n'
mk advisorsplus-app-fe 'NEXT_PUBLIC_GRAPHQL_URL=http://localhost:8080/graphql\nNEXT_PUBLIC_SITE_URL=http://localhost:3001\nTENANT_CODE=aplus\n'
mkdir -p "$T/ws/strapi-mt-be-app/.tmp" "$T/ws/strapi-mt-be-app/public/uploads"
echo "REAL DB" > "$T/ws/strapi-mt-be-app/.tmp/data.db"; echo img > "$T/ws/strapi-mt-be-app/public/uploads/a.png"
for r in strapi-mt-be-app advisorsplus-app-fe; do mkdir -p "$T/wt/$r/node_modules/x"; done
for r in strapi-mt-be-app bff-api-layer advisorsplus-app-fe; do cp "$T/ws/$r/.env" "$T/$r.env.orig"; done
UP=(up --name t1 --strapi "$T/wt/strapi-mt-be-app" --bff "$T/wt/bff-api-layer" --frontend "$T/wt/advisorsplus-app-fe" --tenant aplus)

echo "1. refuses when a port is busy (and starts nothing)"
python3 -m http.server 17081 --bind 127.0.0.1 >/dev/null 2>&1 & BUSY=$!; sleep 1
OUT="$(bash "$PACK/scripts/stack.sh" "${UP[@]}" 2>&1)"; RC=$?
kill $BUSY 2>/dev/null; wait $BUSY 2>/dev/null; sleep 0.5
check "exit 70"                        [ "$RC" -eq 70 ]
check "names the busy port"            grep -q "port 17081 is already in use" <<<"$OUT"
check "nothing left listening"         [ -z "$(up_ports)" ]

echo "2. refuses a worktree without node_modules"
mv "$T/wt/advisorsplus-app-fe/node_modules" "$T/nm.off"
OUT="$(bash "$PACK/scripts/stack.sh" "${UP[@]}" 2>&1)"; RC=$?
mv "$T/nm.off" "$T/wt/advisorsplus-app-fe/node_modules"
check "exit 70"                        [ "$RC" -eq 70 ]
check "says install deps"              grep -q "has no node_modules" <<<"$OUT"

echo "3. up: every service rewired to the stack"
OUT="$(bash "$PACK/scripts/stack.sh" "${UP[@]}" 2>&1)"; RC=$?
check "exit 0"                         [ "$RC" -eq 0 ]
check "all four ports listening"       [ "$(up_ports | wc -l | tr -d ' ')" -eq 4 ]
j() { python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get(sys.argv[2]))" "$T/seen-$1.json" "$2"; }
check "strapi PORT=17338"              [ "$(j strapi PORT)" = 17338 ]
check "strapi webhook -> stack BFF"    [ "$(j strapi BFF_WEBHOOK_URL)" = "http://localhost:17081/webhook/strapi-tenant" ]
check "strapi route-manager -> itself" [ "$(j strapi ROUTE_MANAGER_BASE_URL)" = "http://localhost:17338" ]
check "strapi DB is the COPY"          python3 -c "import os,sys;p=os.path.normpath(os.path.join(sys.argv[1],sys.argv[2]));sys.exit(0 if p.startswith(os.path.realpath(sys.argv[3])) and os.path.exists(p) else 1)" "$(j strapi cwd)" "$(j strapi DATABASE_FILENAME)" "$KIRO_COMMANDER_HOME"
check "strapi quoted secret intact"    [ "$(j strapi SECRET_X)" = "s3cr3t value" ]
check "strapi runs in the PR worktree" [ "$(j strapi cwd)" = "$(cd "$T/wt/strapi-mt-be-app" && pwd -P)" ]
check "uploads copied to worktree"     [ -f "$T/wt/strapi-mt-be-app/public/uploads/a.png" ]
check "bff -> stack Strapi"            [ "$(j bff STRAPI_TENANT_URL)" = "http://localhost:17338" ]
check "bff -> throwaway Redis"         [ "$(j bff REDIS_URL)" = "localhost:17390" ]
check "bff CORS -> stack frontend"     [ "$(j bff CORS_ORIGINS)" = "http://localhost:17101" ]
check "frontend -> stack BFF"          [ "$(j frontend NEXT_PUBLIC_GRAPHQL_URL)" = "http://localhost:17081/graphql" ]
check "frontend tenant"                [ "$(j frontend TENANT_CODE)" = aplus ]
check "stack.env has branches"         grep -q "^KC_BRANCH_FRONTEND=feature-x-dr$" "$KIRO_COMMANDER_HOME/stacks/t1/stack.env"
check "stack.env sources cleanly, tenant domain set" bash -c 'set -eu; set -a; . "$1"; [ "$KC_TENANT_DOMAIN_NAME" = "Advisors Plus" ] && [ "$KC_TENANT_DOMAIN" = aplus ]' _ "$KIRO_COMMANDER_HOME/stacks/t1/stack.env"
check "stack.env has frontend URL"     grep -q "^KC_FRONTEND_URL=http://localhost:17101$" "$KIRO_COMMANDER_HOME/stacks/t1/stack.env"
check "no secret on any command line"  bash -c "! ps -axo command | grep -v grep | grep -qE 's3cr3t|bffsecret'"
for r in strapi-mt-be-app bff-api-layer advisorsplus-app-fe; do
  check "your $r .env untouched"        cmp -s "$T/ws/$r/.env" "$T/$r.env.orig"
  check "no .env written to $r worktree" [ ! -e "$T/wt/$r/.env" ]
done
check "your real DB untouched"         [ "$(cat "$T/ws/strapi-mt-be-app/.tmp/data.db")" = "REAL DB" ]

echo "4. a second up on the same name is refused"
OUT="$(bash "$PACK/scripts/stack.sh" "${UP[@]}" 2>&1)"; RC=$?
check "exit 70"                        [ "$RC" -eq 70 ]

echo "5. down stops everything"
bash "$PACK/scripts/stack.sh" down --name t1 >/dev/null 2>&1; sleep 1
check "no ports listening"             [ -z "$(up_ports)" ]
check "no fake servers left"           bash -c "! pgrep -f '$T/bin/fakesrv.py' >/dev/null"
check "DB copy removed"                [ ! -e "$KIRO_COMMANDER_HOME/stacks/t1/strapi-db" ]
check "logs kept"                      [ -f "$KIRO_COMMANDER_HOME/stacks/t1/strapi.log" ]

echo
if [ "$fails" -eq 0 ]; then echo "PASS"; else echo "FAILED: $fails check(s)"; echo "--- last output:"; echo "$OUT"; exit 1; fi
