#!/usr/bin/env python3
"""Offline test of scripts/shots_table.py: the QA table on the PR shows one row per variant with the three frontend views,
and leaves out Strapi admin shots and steps such as add or remove an item.
    python3 tests/test_shots_table.py
"""
import sys
import unittest
from pathlib import Path
PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import md_lint  # noqa: E402
import shots_table as S  # noqa: E402


def names(*tags, views=("desktop", "tablet", "mobile")):
    out, i = [], 0
    for t in tags:
        for v in views:
            i += 1
            out.append(f"{i:02d}-{t}-frontend-{v}.png")
    return out


class Rows(unittest.TestCase):
    def test_one_row_per_variant_with_three_views_and_nothing_else(self):
        files = names("default", "variant-type-Dark", "variant-type-Light", "add-item", "remove-item") + ["01-variant-type-Dark-admin-filled.png"]
        rows = S.rows(files, None)
        self.assertEqual([r[0] for r in rows], ["type: Dark", "type: Light"])
        self.assertEqual(sorted(rows[0][1]), ["desktop", "mobile", "tablet"])

    def test_the_matrix_gives_schema_order_and_real_labels(self):
        m = {"fields": [{"field": "type", "values": ["Icon copy left", "Numbered"]}, {"field": "dark_mode", "values": ["off", "on"]}]}
        files = names("variant-dark_mode-on", "variant-type-Numbered", "variant-type-Icon-copy-left", "variant-dark_mode-off")
        self.assertEqual([r[0] for r in S.rows(files, m)], ["type: Icon copy left", "type: Numbered", "dark mode: off", "dark mode: on"])

    def test_a_component_without_variants_shows_its_default_and_updates_get_their_own_row(self):
        self.assertEqual([r[0] for r in S.rows(names("default", "add-item"), None)], ["default (story content)"])
        self.assertEqual([r[0] for r in S.rows(names("default", "update-footnote-set", "variant-type-A"), None)], ["change: footnote set", "type: A"])

    def test_a_missing_view_is_said_and_the_table_reads_cleanly(self):
        files = names("variant-type-A") + names("variant-type-B", views=("desktop",))
        text = S.render(files, "https://github.com/o/r/raw/abc/1/def", None, "### QA evidence")
        self.assertIn("| type: B | <img", text)
        self.assertIn("| missing | missing |", text)
        self.assertIn('width="360"', text)
        self.assertEqual(md_lint.lint(text), {"errors": [], "warnings": []}, md_lint.report(md_lint.lint(text)))

    def test_pictures_of_other_pages_are_never_shown(self):
        files = names("variant-type-A", "existing-home", "home-page", "smoke")
        self.assertEqual([r[0] for r in S.rows(files, None)], ["type: A"])

    def test_list_names_exactly_the_files_qa_shots_publishes(self):
        import subprocess, tempfile
        d = Path(tempfile.mkdtemp())
        for f in names("variant-type-A", "existing-home") + ["01-variant-type-A-admin-filled.png"]:
            (d / f).write_bytes(b"x")
        out = subprocess.run([sys.executable, str(PACK / "scripts/shots_table.py"), "--dir", str(d), "--list"], capture_output=True, text=True).stdout.split()
        self.assertEqual(sorted(out), sorted(names("variant-type-A")))

    def test_a_plain_ticket_s_shots_are_shown_by_what_they_show(self):
        files = [f"01-recommended-next-{v}.png" for v in ("desktop", "tablet", "mobile")] + ["02-admin-filled-desktop.png"]
        rows = S.rows(files, None)
        self.assertEqual([r[0] for r in rows], ["recommended next"])
        text = S.render(files, "https://x/raw/s/72/h", None, "### QA evidence")
        self.assertIn("| Shows | Desktop | Tablet | Mobile |", text)
        self.assertNotIn("admin", text)

    def test_variant_shots_still_win_over_anything_else(self):
        files = names("variant-type-A", "existing-home") + [f"01-recommended-next-{v}.png" for v in ("desktop", "tablet", "mobile")]
        self.assertEqual([r[0] for r in S.rows(files, None)], ["type: A"])
        self.assertIn("| Variant |", S.render(files, "b", None, "t"))

    def test_nothing_to_show_is_an_error(self):
        with self.assertRaises(SystemExit):
            S.render(["01-x-admin-filled.png", "02-x-admin-published.png", "03-notes.png"], "b", None, "t")


if __name__ == "__main__":
    unittest.main()
