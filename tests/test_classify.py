#!/usr/bin/env python3
"""Offline test of scripts/classify.py: static / collection / search / filter, from fixtures shaped like the real
Storybook components (PostFeed, InsightsFeed, BlogCards, SearchResults, FilterSection, FeatureCards, ComparisonBox).
    python3 tests/test_classify.py
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACK / "scripts"))
import classify  # noqa: E402

COMPONENTS = {
    "advisors-plus/BlogCard": ("BlogCard", """
export interface BlogCardProps {
  date: string;
  category: BlogCardCategoryType;
  description: string;
  linkLabel: string;
  href: string;
  imageSrc: string;
  imageAlt: string;
}
export const BlogCard = (p: BlogCardProps) => null;"""),
    "advisors-plus/BlogCards": ("BlogCards", """
import { BlogCard } from '../BlogCard';
import type { BlogCardProps } from '../BlogCard';
export interface BlogCardsProps {
  cards: BlogCardProps[];
  darkMode?: boolean;
}
export const BlogCards = (p: BlogCardsProps) => null;"""),
    "advisors-plus/InsightsFeed": ("InsightsFeed", """
import type { BlogCardProps } from '../BlogCard';
export interface InsightsFeedFeatured {
  eyebrow: string;
  date: string;
  title: string;
}
export interface InsightsFeedProps {
  featured: InsightsFeedFeatured;
  cards: BlogCardProps[];
  ariaLabel?: string;
}
export const InsightsFeed = (p: InsightsFeedProps) => null;"""),
    "advisors-plus/FeatureCard": ("FeatureCard", """
export interface FeatureCardProps {
  category: string;
  description: string;
  href: string;
  cardNumber?: string;
  footnote?: string;
  icon?: string;
}
export const FeatureCard = (p: FeatureCardProps) => null;"""),
    "advisors-plus/FeatureCards": ("FeatureCards", """
import type { FeatureCardProps } from '../FeatureCard';
export interface FeatureCardsProps {
  cards: FeatureCardProps[];
  darkMode?: boolean;
}
export const FeatureCards = (p: FeatureCardsProps) => null;"""),
    "advisors-plus/ComparisonBox": ("ComparisonBox", """
export interface ComparisonItem { label: string; icon?: string }
export interface ComparisonCard { eyebrow?: string; title: string; items: ComparisonItem[] }
export interface ComparisonBoxProps {
  withoutCard: ComparisonCard;
  withCard: ComparisonCard;
  darkMode?: boolean;
}
export const ComparisonBox = (p: ComparisonBoxProps) => null;"""),
    "primax/PostFeed": ("PostFeed", """
export interface PostItemData {
  title: string;
  assetType: string;
  duration?: string;
  date: string;
  imageUrl: string;
  link: { href: string };
  isFeatured?: boolean;
}
export interface PostFeedProps {
  title: string;
  posts: PostItemData[];
  initialCount?: number;
  loadMoreCount?: number;
  onLoadMore?: () => void;
  hasMoreResults?: boolean;
}
export const PostFeed = (p: PostFeedProps) => null;"""),
    "primax/SearchResults": ("SearchResults", """
export interface SearchResultItem {
  category: string;
  title: string;
  description: string;
  href?: string;
}
export interface SearchResultsProps {
  query?: string;
  results?: SearchResultItem[];
  totalCount?: number;
  hasMore?: boolean;
  onSearch?: (query: string) => void;
  onLoadMore?: () => void;
}
export const SearchResults = (p: SearchResultsProps) => null;"""),
    "primax/FilterSection": ("FilterSection", """
export interface FilterResultCard {
  id: string;
  assetType?: string;
  durationMinutes?: number;
  timestamp?: string;
  title: string;
  href: string;
}
export interface FilterSectionProps {
  title?: string;
  dropdowns?: { name: string }[];
  results?: FilterResultCard[];
  initialCount?: number;
  onLoadMore?: () => void;
  onDropdownChange?: (name: string, values: string[]) => void;
}
export const FilterSection = (p: FilterSectionProps) => null;"""),
    "primax/LoadMoreList": ("LoadMoreList", """
export interface LoadMoreListProps {
  heading: string;
  onLoadMore?: () => void;
  hasMore?: boolean;
}
export const LoadMoreList = (p: LoadMoreListProps) => null;"""),
    "primax/NewsFeed": ("NewsFeed", """
export interface NewsFeedProps {
  heading: string;
  onLoadMore?: () => void;
  initialCount?: number;
}
export const NewsFeed = (p: NewsFeedProps) => null;"""),
    "primax/Hero": ("Hero", """
export interface HeroProps { title: string; subtitle?: string; ctaLabel?: string; ctaHref?: string }
export const Hero = (p: HeroProps) => null;"""),
}


def build_storybook() -> Path:
    sb = Path(tempfile.mkdtemp(), "storybook-app")
    for rel, (name, src) in COMPONENTS.items():
        d = sb / "src/components/molecules" / rel
        d.mkdir(parents=True)
        (d / f"{name}.tsx").write_text(src)
        (d / f"{name}.stories.tsx").write_text("export default {}")
    return sb


class Classify(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sb = build_storybook()

    def kind(self, tenant, name):
        d = self.sb / "src/components/molecules" / tenant / name
        return classify.analyse(name, d)

    def test_the_four_kinds_and_their_confidence(self):
        cases = [("primax", "PostFeed", "collection", False),
                 ("advisors-plus", "InsightsFeed", "collection", False),
                 ("advisors-plus", "BlogCards", "collection", True),   # a lone list of content-like cards: ask
                 ("primax", "SearchResults", "search", False),
                 ("primax", "FilterSection", "filter", False),
                 ("advisors-plus", "FeatureCards", "static", False),
                 ("advisors-plus", "ComparisonBox", "static", False),
                 ("primax", "Hero", "static", False)]
        for tenant, name, want, ask in cases:
            with self.subTest(name):
                r = self.kind(tenant, name)
                self.assertEqual((r["content_source"], r["ask"]), (want, ask), r)

    def test_paging_props_alone_are_a_hint_not_a_verdict(self):
        r = self.kind("primax", "LoadMoreList")
        self.assertEqual((r["content_source"], r["confidence"], r["ask"]), ("static", "low", True))
        self.assertIn("paging props", " ".join(r["evidence"]))
        feed = self.kind("primax", "NewsFeed")  # paging + a feed-like name is enough to call it, but not to be sure
        self.assertEqual((feed["content_source"], feed["confidence"], feed["ask"]), ("collection", "medium", True))

    def test_evidence_says_why(self):
        r = self.kind("primax", "PostFeed")
        text = " ".join(r["evidence"])
        self.assertIn("`posts: PostItemData[]` is a list of content-entry cards", text)
        self.assertIn("paging props", text)
        self.assertIn("editorial cards", " ".join(self.kind("advisors-plus", "FeatureCards")["evidence"]))
        self.assertIn("search props: query", " ".join(self.kind("primax", "SearchResults")["evidence"]))

    def test_an_item_needs_a_date_a_link_and_a_category_or_image(self):
        f = classify.content_like
        self.assertTrue(f({"date": "", "href": "", "category": ""}))
        self.assertTrue(f({"publishDate": "", "link": "", "imageUrl": ""}))
        self.assertFalse(f({"category": "", "description": "", "href": ""}), "no date: editorial")
        self.assertFalse(f({"date": "", "category": ""}), "no link")
        self.assertFalse(f({"date": "", "href": ""}), "nothing else content-like")

    def test_interfaces_are_parsed_with_nested_braces_and_optional_fields(self):
        t = classify.interfaces("export interface A extends B {\n  x?: string;\n  cb: (a: { y: number }) => void;\n  list: Foo[];\n}\ninterface C { z: Array<Foo> }")
        self.assertEqual(set(t["A"]), {"x", "cb", "list"})
        self.assertEqual(classify.element_type(t["A"]["list"]), "Foo")
        self.assertEqual(classify.element_type(t["C"]["z"]), "Foo")
        self.assertIsNone(classify.element_type("string"))

    def test_cli_reads_a_story_url_and_reports_a_recommendation(self):
        ws = self.sb.parent
        r = subprocess.run([sys.executable, str(PACK / "scripts/classify.py"),
                            "https://s.example/?path=/docs/tenants-primax-components-filter-section--docs",
                            "--storybook", str(self.sb), "--root", str(ws)], capture_output=True, text=True,
                           env={"PATH": "/usr/bin:/bin", "KIRO_COMMANDER_HOME": str(ws / "home")})
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["component"], d["tenant"], d["content_source"]), ("FilterSection", "primax", "filter"))
        self.assertIn("filter", d["recommendation"].lower())
        self.assertIn("same_name_in_other_tenants", d["reuse"])
        self.assertEqual(d["reuse"]["same_name_in_other_tenants"], ["primax"])

    def test_an_unknown_component_is_an_error_not_a_guess(self):
        r = subprocess.run([sys.executable, str(PACK / "scripts/classify.py"), "NoSuchThing", "--tenant", "aplus",
                            "--storybook", str(self.sb), "--root", str(self.sb.parent)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("no component", r.stderr)

    def test_recommendations(self):
        no_dyn = {"strapi_dynamic": [], "wired": None}
        dyn = {"strapi_dynamic": [{"file": "src/components/dynamic/post-feed.json"}], "wired": {"wired": True}}
        self.assertIn("Static", classify.recommend("static", no_dyn, "aplus"))
        self.assertIn("route", classify.recommend("search", no_dyn, "aplus"))
        self.assertIn("creates the first", classify.recommend("collection", no_dyn, "aplus"))
        r = classify.recommend("collection", dyn, "aplus")
        self.assertIn("post-feed", r)
        self.assertIn("already wired", r)
        self.assertIn("NOT added to Strapi", r)
        self.assertIn("tag dimensions", classify.recommend("filter", dyn, "primax"))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
