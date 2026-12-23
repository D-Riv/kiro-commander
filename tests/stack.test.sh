#!/usr/bin/env bash
# Offline test of scripts/stack.sh. Fake `npm`, `npx` and `make`/`go` stand in for Strapi,
# Next and the Go build: each one starts a tiny HTTP server on the port it was given and
# records the environment it saw. No real service, no network; a throwaway registry.
#   bash tests/stack.test.sh
set -uo pipefail

PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; [ -n "${KC_TEST_KEEP:-}" ] && echo "keeping $T" || trap 'for n in t1 t2 t3 t4; do bash "$PACK/scripts/stack.sh" down --name $n >/dev/null 2>&1; done; rm -rf "$T"' EXIT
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
        "REDIS_URL","CORS_ORIGINS","NEXT_PUBLIC_GRAPHQL_URL","NEXT_PUBLIC_SITE_URL","TENANT_CODE","SECRET_X",
        "STRAPI_FORM_HANDLER_MOCK","PARDOT_API_KEY","STRAPI_TELEMETRY_DISABLED"]
json.dump({k: os.environ.get(k) for k in keys} | {"cwd": os.getcwd()}, open(os.path.join(os.environ["KC_T"], f"seen-{label}.json"), "w"))
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
PY
cat > "$T/bin/npm" <<'SH'
#!/usr/bin/env bash
[ "$1 $2" = "run build" ] && { touch built.marker; exit 0; }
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
mk strapi-be-app 'PORT=1337\nHOST=0.0.0.0\nROUTE_MANAGER_BASE_URL=http://localhost:1337\nBFF_WEBHOOK_URL=http://localhost:8080/webhook/strapi-tenant\nSECRET_X="s3cr3t value"\n'
mk bff-api    'PORT=8080\nSTRAPI_TENANT_URL=http://localhost:1337\nREDIS_URL=localhost:6379\nCORS_ORIGINS=http://localhost:3001\nSECRET_X=bffsecret\n'
mk tenant1-app-fe 'NEXT_PUBLIC_GRAPHQL_URL=http://localhost:8080/graphql\nNEXT_PUBLIC_SITE_URL=http://localhost:3001\nTENANT_CODE=tenant1\n'
mkdir -p "$T/ws/strapi-be-app/.tmp" "$T/ws/strapi-be-app/public/uploads"
echo "REAL DB" > "$T/ws/strapi-be-app/.tmp/data.db"; echo img > "$T/ws/strapi-be-app/public/uploads/a.png"
for r in strapi-be-app tenant1-app-fe; do mkdir -p "$T/wt/$r/node_modules/x"; done
for r in strapi-be-app bff-api tenant1-app-fe; do cp "$T/ws/$r/.env" "$T/$r.env.orig"; done
UP=(up --name t1 --strapi "$T/wt/strapi-be-app" --bff "$T/wt/bff-api" --frontend "$T/wt/tenant1-app-fe" --tenant tenant1)

echo "1. refuses when a port is busy (and starts nothing)"
python3 -m http.server 17081 --bind 127.0.0.1 >/dev/null 2>&1 & BUSY=$!; sleep 1
OUT="$(bash "$PACK/scripts/stack.sh" "${UP[@]}" 2>&1)"; RC=$?
kill $BUSY 2>/dev/null; wait $BUSY 2>/dev/null; sleep 0.5
check "exit 70"                        [ "$RC" -eq 70 ]
check "names the busy port"            grep -q "port 17081 is already in use" <<<"$OUT"
check "nothing left listening"         [ -z "$(up_ports)" ]

echo "2. refuses a worktree without node_modules"
mv "$T/wt/tenant1-app-fe/node_modules" "$T/nm.off"
OUT="$(bash "$PACK/scripts/stack.sh" "${UP[@]}" 2>&1)"; RC=$?
mv "$T/nm.off" "$T/wt/tenant1-app-fe/node_modules"
check "exit 70"                        [ "$RC" -eq 70 ]
check "says install deps"              grep -q "has no node_modules" <<<"$OUT"

echo "3. up: every service rewired to the stack"
OUT="$(bash "$PACK/scripts/stack.sh" "${UP[@]}" 2>&1)"; RC=$?
check "exit 0"                         [ "$RC" -eq 0 ]
check "all four ports listening"       [ "$(up_ports | wc -l | tr -d ' ')" -eq 4 ]
j() { python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get(sys.argv[2]))" "$T/seen-$1.json" "$2"; }
check "strapi PORT=17338"              [ "$(j strapi PORT)" = 17338 ]
check "strapi webhook -> stack BFF"    [ "$(j strapi BFF_WEBHOOK_URL)" = "http://localhost:17081/webhook/strapi-tenant" ]
check "strapi example-plugin -> itself" [ "$(j strapi ROUTE_MANAGER_BASE_URL)" = "http://localhost:17338" ]
check "strapi DB is the COPY"          python3 -c "import os,sys;p=os.path.normpath(os.path.join(sys.argv[1],sys.argv[2]));sys.exit(0 if p.startswith(os.path.realpath(sys.argv[3])) and os.path.exists(p) else 1)" "$(j strapi cwd)" "$(j strapi DATABASE_FILENAME)" "$KIRO_COMMANDER_HOME"
check "strapi quoted secret intact"    [ "$(j strapi SECRET_X)" = "s3cr3t value" ]
check "strapi runs in the PR worktree" [ "$(j strapi cwd)" = "$(cd "$T/wt/strapi-be-app" && pwd -P)" ]
check "uploads copied to worktree"     [ -f "$T/wt/strapi-be-app/public/uploads/a.png" ]
check "bff -> stack Strapi"            [ "$(j bff STRAPI_TENANT_URL)" = "http://localhost:17338" ]
check "bff -> throwaway Redis"         [ "$(j bff REDIS_URL)" = "localhost:17390" ]
check "bff CORS -> stack frontend"     [ "$(j bff CORS_ORIGINS)" = "http://localhost:17101" ]
check "frontend -> stack BFF"          [ "$(j frontend NEXT_PUBLIC_GRAPHQL_URL)" = "http://localhost:17081/graphql" ]
check "frontend tenant"                [ "$(j frontend TENANT_CODE)" = tenant1 ]
check "stack.env has branches"         grep -q "^KC_BRANCH_FRONTEND=feature-x-dr$" "$KIRO_COMMANDER_HOME/stacks/t1/stack.env"
check "stack.env sources cleanly, tenant domain set" bash -c 'set -eu; set -a; . "$1"; [ "$KC_TENANT_DOMAIN_NAME" = "Tenant One" ] && [ "$KC_TENANT_DOMAIN" = tenant1 ]' _ "$KIRO_COMMANDER_HOME/stacks/t1/stack.env"
check "stack.env has frontend URL"     grep -q "^KC_FRONTEND_URL=http://localhost:17101$" "$KIRO_COMMANDER_HOME/stacks/t1/stack.env"
check "no secret on any command line"  bash -c "! ps -axo command | grep -v grep | grep -qE 's3cr3t|bffsecret'"
for r in strapi-be-app bff-api tenant1-app-fe; do
  check "your $r .env untouched"        cmp -s "$T/ws/$r/.env" "$T/$r.env.orig"
  check "no .env written to $r worktree" [ ! -e "$T/wt/$r/.env" ]
done
check "your real DB untouched"         [ "$(cat "$T/ws/strapi-be-app/.tmp/data.db")" = "REAL DB" ]

echo "4. a second up on the same name is refused"
OUT="$(bash "$PACK/scripts/stack.sh" "${UP[@]}" 2>&1)"; RC=$?
check "exit 70"                        [ "$RC" -eq 70 ]

echo "5. down stops everything"
bash "$PACK/scripts/stack.sh" down --name t1 >/dev/null 2>&1; sleep 1
check "no ports listening"             [ -z "$(up_ports)" ]
check "no fake servers left"           bash -c "! pgrep -f '$T/bin/fakesrv.py' >/dev/null"
check "DB copy removed"                [ ! -e "$KIRO_COMMANDER_HOME/stacks/t1/strapi-db" ]
check "logs kept"                      [ -f "$KIRO_COMMANDER_HOME/stacks/t1/strapi.log" ]
check "env copies (secrets) removed"      [ ! -e "$KIRO_COMMANDER_HOME/stacks/t1/strapi.env" ] && [ ! -e "$KIRO_COMMANDER_HOME/stacks/t1/bff.env" ]

echo "6. strapi-only: Strapi alone, from a copy, with a plugin swapped in"
M="$T/ws/strapi-be-app"
printf 'PARDOT_API_KEY=real-pardot-key\nKEEP=1\n' >> "$M/.env"
mkdir -p "$M/src/plugins/other/node_modules/z" "$M/src/plugins/other/dist"; echo keep > "$M/src/plugins/other/dist/o.js"; mkdir -p "$M/node_modules/x" "$M/src/plugins/routep/node_modules/y" "$M/src/plugins/routep/dist" "$T/orig-linked"
printf '{"name":"routep-pkg","scripts":{"build":"x"}}' > "$M/src/plugins/routep/package.json"; mkdir -p "$M/node_modules/routep-pkg"; echo published > "$M/node_modules/routep-pkg/v.txt"; echo old > "$M/src/plugins/routep/server-old.ts"; echo oldbuild > "$M/src/plugins/routep/dist/index.js"
echo precious > "$T/orig-linked/keep.txt"; ln -s "$T/orig-linked" "$M/src/plugins/linked"
mkdir -p "$T/pwt/server" "$T/pwt/.git"; printf '{"name":"routep-pkg","scripts":{"build":"x"}}' > "$T/pwt/package.json"; echo new > "$T/pwt/server/new.ts"
mkdir -p "$T/pwt2"; printf '{"scripts":{"build":"x"}}' > "$T/pwt2/package.json"; echo fixed > "$T/pwt2/fix.ts"
cp "$M/.env" "$T/strapi-main.env.after"
SO=(up --name t2 --strapi-only --strapi "$M" --plugin "routep=$T/pwt" --plugin "linked=$T/pwt2" --main "$T/ws")
OUT="$(bash "$PACK/scripts/stack.sh" "${SO[@]}" 2>&1)"; RC=$?
RUN2="$KIRO_COMMANDER_HOME/stacks/t2"
check "exit 0"                          [ "$RC" -eq 0 ]
check "only the Strapi port is listening" [ "$(up_ports | tr '\n' ' ')" = "17338 " ]
check "runs from the copy, not your checkout" [ "$(j strapi cwd)" = "$(cd "$RUN2/app" && pwd -P)" ]
check "webhook muted (never your BFF)"  [ "$(j strapi BFF_WEBHOOK_URL)" = "http://127.0.0.1:9/webhook/strapi-tenant" ]
check "form handler mocked"             [ "$(j strapi STRAPI_FORM_HANDLER_MOCK)" = true ]
check "pardot key blanked"              [ -z "$(j strapi PARDOT_API_KEY | tr -d 'None')" ]
check "DB is the COPY"                  python3 -c "import os,sys;p=os.path.normpath(os.path.join(sys.argv[1],sys.argv[2]));sys.exit(0 if p.startswith(os.path.realpath(sys.argv[3])) and os.path.exists(p) else 1)" "$(j strapi cwd)" "$(j strapi DATABASE_FILENAME)" "$KIRO_COMMANDER_HOME"
check "plugin sources swapped in"       [ -f "$RUN2/app/src/plugins/routep/server/new.ts" ]
check "old plugin source removed"       [ ! -e "$RUN2/app/src/plugins/routep/server-old.ts" ]
check "plugin under test gets its own node_modules copy" [ -d "$RUN2/app/src/plugins/routep/node_modules/y" ] && [ ! -L "$RUN2/app/src/plugins/routep/node_modules" ]
check "other plugins' node_modules are linked, not copied" [ -L "$RUN2/app/src/plugins/other/node_modules" ] && [ -d "$RUN2/app/src/plugins/other/node_modules/z" ]
check "other plugins' sources are copied" [ -f "$RUN2/app/src/plugins/other/dist/o.js" ] && [ ! -L "$RUN2/app/src/plugins/other/dist" ]
check "the app's own node_modules is a copy" [ -d "$RUN2/app/node_modules/x" ] && [ ! -L "$RUN2/app/node_modules" ]
check "plugin rebuilt in the copy"      [ -f "$RUN2/app/src/plugins/routep/built.marker" ]
check "plugin .git not copied in"       [ ! -e "$RUN2/app/src/plugins/routep/.git" ]
check "a symlinked plugin becomes a real copy" [ -d "$RUN2/app/src/plugins/linked" ] && [ ! -L "$RUN2/app/src/plugins/linked" ] && [ -f "$RUN2/app/src/plugins/linked/fix.ts" ]
check "the symlink's original untouched" [ "$(cat "$T/orig-linked/keep.txt")" = precious ] && [ ! -e "$T/orig-linked/fix.ts" ]
check "your plugin checkout untouched"  [ -f "$M/src/plugins/routep/server-old.ts" ] && [ ! -e "$M/src/plugins/routep/server/new.ts" ] && [ ! -e "$M/src/plugins/routep/built.marker" ] && [ "$(cat "$M/src/plugins/routep/dist/index.js")" = oldbuild ]
check "your .env untouched"             cmp -s "$M/.env" "$T/strapi-main.env.after"
check "admin login limit off in the copy" grep -q "rateLimit: { enabled: false }" "$RUN2/app/config/env/development/admin.js"
check "(a JS app gets a .js override)"     [ ! -e "$RUN2/app/config/env/development/admin.ts" ]
check "your config folder untouched"    [ ! -e "$M/config/env" ]
check "your DB untouched"               [ "$(cat "$M/.tmp/data.db")" = "REAL DB" ]
check "stack.env says strapi-only"      grep -q "^KC_STACK_MODE=strapi-only$" "$RUN2/stack.env"
check "an npm-installed plugin runs from the plugin under test" [ -L "$RUN2/app/node_modules/routep-pkg" ] && [ "$(cd "$RUN2/app/node_modules/routep-pkg" && pwd -P)" = "$(cd "$RUN2/app/src/plugins/routep" && pwd -P)" ]
check "stack.env records the replaced package" grep -q '^KC_PLUGINS_FROM_NPM_REPLACED="routep-pkg"$' "$RUN2/stack.env"
check "your installed package untouched" [ "$(cat "$M/node_modules/routep-pkg/v.txt")" = published ] && [ ! -L "$M/node_modules/routep-pkg" ]
check "stack.env has the app copy"      grep -q "^KC_APP_DIR=$RUN2/app$" "$RUN2/stack.env"
check "stack.env sources cleanly"       bash -c 'set -eu; set -a; . "$1"; [ "$KC_STRAPI_PORT" = 17338 ]' _ "$RUN2/stack.env"
check "no BFF or frontend started"      [ ! -e "$T/seen-bff.json.t2" ] && [ ! -f "$RUN2/bff.pid" ] && [ ! -f "$RUN2/frontend.pid" ]
echo "7. strapi-only: a plugin that does not build is refused, and so is a busy port"
mkdir -p "$T/pbad"; printf '{"scripts":{"build":"x"}}' > "$T/pbad/package.json"
bash "$PACK/scripts/stack.sh" down --name t2 >/dev/null 2>&1; sleep 1
check "down removed the app copy"       [ ! -e "$RUN2/app" ]
check "down kept the logs"              [ -f "$RUN2/strapi.log" ]
mv "$T/bin/npm" "$T/bin/npm.real"; printf '#!/usr/bin/env bash\n[ "$1 $2" = "run build" ] && { echo "TS error" >&2; exit 2; }\nexec "$KC_T/bin/npm.real" "$@"\n' > "$T/bin/npm"; chmod +x "$T/bin/npm"
OUT="$(bash "$PACK/scripts/stack.sh" up --name t3 --strapi-only --strapi "$M" --plugin "routep=$T/pbad" --main "$T/ws" 2>&1)"; RC=$?
check "exit 70 and says the plugin does not build" [ "$RC" -eq 70 ] && grep -q "does not build with these changes" <<<"$OUT"
check "nothing left listening"          [ -z "$(up_ports)" ]
mv "$T/bin/npm.real" "$T/bin/npm"
python3 -m http.server 17338 --bind 127.0.0.1 >/dev/null 2>&1 & BUSY=$!; sleep 1
OUT="$(bash "$PACK/scripts/stack.sh" up --name t3 --strapi-only --strapi "$M" --main "$T/ws" 2>&1)"; RC=$?
kill $BUSY 2>/dev/null; wait $BUSY 2>/dev/null; sleep 0.5
check "busy port: exit 70"              [ "$RC" -eq 70 ] && grep -q "port 17338 is already in use" <<<"$OUT"
echo "8. strapi-only: an app worktree's sources win, the checkout's gitignored files stay"
mkdir -p "$T/wt/strapi-be-app/src"; echo changed > "$T/wt/strapi-be-app/src/index.ts"
OUT="$(bash "$PACK/scripts/stack.sh" up --name t4 --strapi-only --strapi "$T/wt/strapi-be-app" --main "$T/ws" 2>&1)"; RC=$?
RUN4="$KIRO_COMMANDER_HOME/stacks/t4"
check "exit 0"                          [ "$RC" -eq 0 ]
check "the worktree's source is used"   [ "$(cat "$RUN4/app/src/index.ts")" = changed ]
check "the checkout's plugins stay"     [ -f "$RUN4/app/src/plugins/routep/server-old.ts" ]
check "the checkout's node_modules stay" [ -d "$RUN4/app/node_modules/x" ]
check "the checkout's .env stays"       grep -q "^KEEP=1$" "$RUN4/app/.env"
check "branch recorded"                 grep -q "^KC_BRANCH_STRAPI=feature-x-dr$" "$RUN4/stack.env"
bash "$PACK/scripts/stack.sh" down --name t4 >/dev/null 2>&1
echo
if [ "$fails" -eq 0 ]; then echo "PASS"; else echo "FAILED: $fails check(s)"; echo "--- last output:"; echo "$OUT"; exit 1; fi
