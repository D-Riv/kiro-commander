#!/usr/bin/env python3
"""Offline test of scripts/enum_matrix.py: reading every enum and toggle from a Strapi component schema, and checking that a QA
run's screenshots cover each value. Also the QA handoff's variant-coverage record.
    python3 tests/test_enum_matrix.py
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import enum_matrix as E  # noqa: E402
import handoff  # noqa: E402

BOX = {"attributes": {
    "title": {"type": "string"},
    "type": {"type": "enumeration", "enum": ["Light", "Dark", "Brand blue"], "default": "Light"},
    "size": {"type": "enumeration", "enum": ["sm", "md", "lg"]},                       # no default
    "show_icon": {"type": "boolean", "default": True},
    "sticky": {"type": "boolean"},                                                      # no default
    "items": {"type": "component", "repeatable": True, "component": "shared.row"},
    "body": {"type": "richtext"}}}
ROW = {"attributes": {"align": {"type": "enumeration", "enum": ["left", "right"], "default": "left"},
                      "deep": {"type": "component", "component": "shared.leaf"}}}
LEAF = {"attributes": {"tone": {"type": "enumeration", "enum": ["a", "b"], "default": "a"},
                       "deeper": {"type": "component", "component": "shared.too-deep"}}}
TOO_DEEP = {"attributes": {"hidden": {"type": "enumeration", "enum": ["x"], "default": "x"}}}


def strapi_tree() -> Path:
    t = Path(tempfile.mkdtemp())
    for rel, doc in {"sections/comparison-box": BOX, "shared/row": ROW, "shared/leaf": LEAF, "shared/too-deep": TOO_DEEP}.items():
        f = t / "src" / "components" / f"{rel}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(doc))
    return t


class Matrix(unittest.TestCase):
    def setUp(self):
        self.t = strapi_tree()
        self.doc = E.build(self.t, "ComparisonBox")
        self.by = {f["field"]: f for f in self.doc["fields"]}

    def test_every_enum_and_toggle_is_listed_and_other_fields_are_not(self):
        self.assertEqual(sorted(self.by), ["items.align", "items.deep.tone", "show_icon", "size", "sticky", "type"])

    def test_the_default_comes_last_so_one_field_at_a_time_leaves_it_at_its_default(self):
        self.assertEqual(self.by["type"]["values"], ["Dark", "Brand blue", "Light"])
        self.assertEqual(self.by["show_icon"]["values"], ["off", "on"])
        self.assertEqual(self.by["items.align"]["values"], ["right", "left"])

    def test_a_field_with_no_schema_default_says_so_and_keeps_schema_order(self):
        self.assertIsNone(self.by["size"]["default"])
        self.assertEqual(self.by["size"]["values"], ["sm", "md", "lg"])
        self.assertIsNone(self.by["sticky"]["default"])
        self.assertEqual(self.by["sticky"]["values"], ["on", "off"])

    def test_nested_fields_are_marked_and_the_depth_is_capped(self):
        self.assertEqual((self.by["items.align"]["nested"], self.by["items.align"]["repeatable"]), (True, True))
        self.assertEqual((self.by["items.deep.tone"]["nested"], self.by["items.deep.tone"]["repeatable"]), (True, False))
        self.assertNotIn("items.deep.deeper.hidden", self.by)
        self.assertEqual((self.by["type"]["nested"], self.by["type"]["kind"], self.by["show_icon"]["kind"]), (False, "enum", "toggle"))
        self.assertEqual(self.by["show_icon"]["label_hint"], "show icon")

    def test_only_narrows_to_the_fields_an_update_touches_and_rejects_unknown_names(self):
        d = E.build(self.t, "comparison-box", ["type"])
        self.assertEqual([f["field"] for f in d["fields"]], ["type"])
        with self.assertRaisesRegex(E.MatrixError, "no enum or toggle named colour"):
            E.build(self.t, "ComparisonBox", ["type", "colour"])

    def test_a_missing_or_ambiguous_component_is_explained(self):
        with self.assertRaisesRegex(E.MatrixError, "no Strapi component 'nothing-here'"):
            E.build(self.t, "NothingHere")
        other = self.t / "src" / "components" / "dynamic" / "comparison-box.json"
        other.parent.mkdir(); other.write_text(json.dumps(BOX))
        with self.assertRaisesRegex(E.MatrixError, "several categories"):
            E.build(self.t, "ComparisonBox")
        self.assertEqual(len(E.build(self.t, "ComparisonBox", file=other)["fields"]), 6)

    def test_an_enumeration_with_no_values_is_refused(self):
        (self.t / "src/components/sections/comparison-box.json").write_text(json.dumps({"attributes": {"t": {"type": "enumeration", "enum": []}}}))
        with self.assertRaisesRegex(E.MatrixError, "no values"):
            E.build(self.t, "ComparisonBox")

    def test_the_cli_writes_the_matrix_file(self):
        out = self.t / "m.json"
        r = subprocess.run([sys.executable, str(PACK / "scripts/enum_matrix.py"), "matrix", "ComparisonBox", "--strapi", str(self.t), "--out", str(out)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(json.loads(out.read_text())["fields"]), 6)
        bad = subprocess.run([sys.executable, str(PACK / "scripts/enum_matrix.py"), "matrix", "Nope", "--strapi", str(self.t)], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 2)


MATRIX = {"fields": [{"field": "type", "kind": "enum", "values": ["Dark", "Brand blue", "Light"]},
                     {"field": "show_icon", "kind": "toggle", "values": ["off", "on"]}]}


def shoot(d: Path, names: list[str]) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    for i, n in enumerate(names, 1):
        (d / f"{i:02d}-{n}.png").write_bytes(b"png")
    return d


def full_set() -> list[str]:
    n = ["add-component-frontend-desktop"]
    for f, vals in (("type", ["Dark", "Brand-blue", "Light"]), ("show_icon", ["off", "on"])):
        for i, v in enumerate(vals):
            n += [f"variant-{f}-{v}-frontend-{vp}" for vp in E.FRONTEND_VIEWPORTS]
            if i == 0:
                n += [f"variant-{f}-{v}-admin-filled", f"variant-{f}-{v}-admin-published"]
    return n


class Coverage(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def check(self, names, waive=None):
        return E.coverage(MATRIX, shoot(Path(tempfile.mkdtemp(dir=self.d)), names), waive)

    def test_a_complete_run_is_covered(self):
        cov = self.check(full_set())
        self.assertTrue(cov["ok"], cov)
        self.assertIn("every enum value and toggle is covered", E.report(cov))

    def test_a_value_with_no_shots_is_reported_by_name(self):
        cov = self.check([n for n in full_set() if "Brand-blue" not in n])
        self.assertFalse(cov["ok"])
        self.assertEqual(cov["fields"][0]["missing"], ["Brand blue"])
        self.assertIn("missing: Brand blue", E.report(cov))

    def test_each_frontend_viewport_is_required_including_tablet(self):
        for vp in E.FRONTEND_VIEWPORTS:
            with self.subTest(vp):
                cov = self.check([n for n in full_set() if n != f"variant-type-Light-frontend-{vp}"])
                self.assertEqual(cov["fields"][0]["missing"], [f"Light (no {vp} shot)"])
                self.assertFalse(cov["ok"])

    def test_every_field_needs_one_strapi_admin_shot_but_not_one_per_value(self):
        cov = self.check([n for n in full_set() if not n.startswith("variant-show_icon") or "admin" not in n])
        self.assertFalse(cov["ok"])
        self.assertEqual([x["admin_shot"] for x in cov["fields"]], [True, False])
        self.assertIn("no Strapi admin shot", E.report(cov))

    def test_a_shot_for_a_value_that_merely_shares_a_prefix_does_not_count(self):
        names = [n for n in full_set() if "variant-type-Light-" not in n] + [f"variant-type-Light-x-frontend-{vp}" for vp in E.FRONTEND_VIEWPORTS]
        self.assertEqual(self.check(names)["fields"][0]["missing"], ["Light"])

    def test_a_waiver_needs_a_reason_and_is_reported(self):
        names = [n for n in full_set() if "variant-show_icon-on-" not in n]
        self.assertFalse(self.check(names)["ok"])
        cov = self.check(names, E.parse_waivers(["show_icon=on:needs a licensed icon pack the stack lacks"]))
        self.assertTrue(cov["ok"])
        self.assertEqual(cov["fields"][1]["waived"], {"on": "needs a licensed icon pack the stack lacks"})
        self.assertIn("waived: on: needs a licensed icon pack", E.report(cov))
        for bad in ("show_icon=on", "show_icon=on:", "show_icon=on:  ", "nonsense"):
            with self.subTest(bad):
                with self.assertRaises(E.MatrixError):
                    E.parse_waivers([bad])
        with self.assertRaisesRegex(E.MatrixError, "not in the matrix"):
            self.check(names, {("show_icon", "maybe"): "r"})

    def test_a_value_with_odd_characters_uses_the_same_slug_as_the_spec_helper(self):
        self.assertEqual(E.slug("variant-type-Brand blue (new)"), "variant-type-Brand-blue-new-")
        self.assertEqual(E.slug("variant-items.align-left"), "variant-items-align-left")
        self.assertEqual(E.slug("variant-type-Café"), "variant-type-Caf-")  # JS \\w is ASCII only, so so is ours

    def test_the_viewports_match_the_spec_helper_so_a_renamed_one_cannot_hide_a_gap(self):
        ts = (PACK / "playbooks/multi-tenant-component-create/e2e/kc-helpers.ts").read_text()
        block = ts[ts.index("export const VIEWPORTS"):]
        block = block[:block.index("];")]
        names = tuple(re.findall(r"name: '(\w+)'", block))
        self.assertEqual(names, ("desktop", "tablet", "mobile"))
        self.assertEqual(E.FRONTEND_VIEWPORTS, names)

    def test_the_cli_exits_1_when_something_is_missing(self):
        m = self.d / "m.json"; m.write_text(json.dumps(MATRIX))
        run = lambda s: subprocess.run([sys.executable, str(PACK / "scripts/enum_matrix.py"), "coverage", "--matrix", str(m), "--shots", str(s)], capture_output=True, text=True)
        self.assertEqual(run(shoot(self.d / "ok", full_set())).returncode, 0)
        r = run(shoot(self.d / "short", full_set()[:5]))
        self.assertEqual(r.returncode, 1)
        self.assertIn("NOT covered", r.stdout)
        self.assertEqual(run(self.d / "nowhere").returncode, 1)


class HandoffRecord(unittest.TestCase):
    QA = {"from": "qa", "to": "human", "summary": "s", "result": "pass", "acs": [{"ac": "a", "result": "pass"}],
          "local_tests": "npm run test:e2e", "repos": [{"repo": "a/b", "pr": 1, "head": "h"}]}

    def cov(self, **over):
        c = E.coverage(MATRIX, shoot(Path(tempfile.mkdtemp()), full_set()))
        c.update(over)
        return c

    def test_a_pass_with_full_variant_coverage_is_accepted_and_shown(self):
        p = {**self.QA, "variants": self.cov()}
        handoff.validate(p)
        text = handoff.render({**p, "v": 1, "item_id": "1"})
        self.assertIn("### Variant coverage", text)
        self.assertIn("type", text)

    def test_a_pass_with_an_uncovered_value_is_refused(self):
        bad = E.coverage(MATRIX, shoot(Path(tempfile.mkdtemp()), [n for n in full_set() if "Light" not in n]))
        with self.assertRaisesRegex(handoff.HandoffError, "variant coverage is incomplete"):
            handoff.validate({**self.QA, "variants": bad})
        handoff.validate({**self.QA, "result": "fail", "to": "build", "acs": [{"ac": "a", "result": "fail"}], "variants": bad})  # a fail may report it

    def test_a_handoff_without_the_record_still_works(self):
        handoff.validate(self.QA)
        self.assertNotIn("Variant coverage", handoff.render({**self.QA, "v": 1, "item_id": "1"}))

    def test_a_malformed_record_is_refused(self):
        with self.assertRaisesRegex(handoff.HandoffError, "variants must"):
            handoff.validate({**self.QA, "variants": {"ok": True}})


if __name__ == "__main__":
    unittest.main()
