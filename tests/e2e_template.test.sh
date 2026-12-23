#!/usr/bin/env bash
# The shared e2e helpers and the spec template must type-check together under strict TypeScript.
# Needs a node_modules with @playwright/test + typescript: set KC_TS_NODE_MODULES, or it uses the
# first QA worktree that has one. Skips (exit 0) when none is found: no network, nothing installed.
set -euo pipefail
PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NM="${KC_TS_NODE_MODULES:-}"
if [ -z "$NM" ]; then
  for d in "$HOME"/.kiro/kiro-commander/worktrees/*/node_modules; do
    if [ -d "$d/@playwright/test" ] && [ -x "$d/.bin/tsc" ]; then NM="$d"; break; fi
  done
fi
if [ -z "$NM" ] || [ ! -x "$NM/.bin/tsc" ] || [ ! -d "$NM/@playwright/test" ]; then echo "SKIP: no node_modules with @playwright/test + typescript"; exit 0; fi
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/e2e/kc" "$T/e2e/components"
H="$PACK/playbooks/multi-tenant-component-create"
cp "$H/e2e/kc-helpers.ts" "$T/e2e/kc/kc-helpers.ts"
cp "$H/e2e-spec.template.ts" "$T/e2e/components/t.e2e.ts"
ln -s "$NM" "$T/node_modules"
run() { (cd "$T" && ./node_modules/.bin/tsc --noEmit --strict --skipLibCheck --target es2022 --module esnext --moduleResolution bundler --types node e2e/components/t.e2e.ts e2e/kc/kc-helpers.ts); }
run || { echo "FAIL: helpers + template do not type-check"; exit 1; }
# guard: the check must be able to fail (a missing export used by the template is caught)
sed -i.bak 's/export async function saveAndPublish/async function saveAndPublish/' "$T/e2e/kc/kc-helpers.ts"
if run >/dev/null 2>&1; then echo "FAIL: type-check does not catch a missing export"; exit 1; fi
echo PASS
