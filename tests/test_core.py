"""バリデーションとローテーションの単体テスト（python -m unittest discover tests）。"""

from __future__ import annotations

import random
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from offers import is_listed, is_postable, pick_topic, select_offer  # noqa: E402
from threads_client import PostValidationError, validate_post_text  # noqa: E402

NG = {
    "common": ["絶対内定", "100%", "No.1"],
    "ad_only": ["絶対", "必ず", "誰でも"],
    "fake_experience_phrases": ["使ってみ", "のおかげで内定"],
}
OFFER = {"offer_id": "x:1", "ng_words": ["年収1000万確実"], "pr_required": True}


def _offer(oid: str, cat: str) -> dict:
    return {"offer_id": oid, "category_id": cat, "affiliate_url": "https://example.com", "active": True}


class ValidateTest(unittest.TestCase):
    def _v(self, text: str, post_type: str = "offer", **kw):
        kw.setdefault("ng_words_cfg", NG)
        kw.setdefault("offer", OFFER if post_type != "empathy" else None)
        return validate_post_text(text, post_type, **kw)

    def assertBlocked(self, text: str, post_type: str = "offer", contains: str = "", **kw):
        with self.assertRaises(PostValidationError) as ctx:
            self._v(text, post_type, **kw)
        if contains:
            self.assertTrue(any(contains in p for p in ctx.exception.problems), ctx.exception.problems)

    def test_ok_offer(self):
        self.assertTrue(self._v("PR｜30代の転職で迷ったら\n整理のしかたをまとめました"))

    def test_pr_required_on_first_line(self):
        self.assertBlocked("30代の転職で迷ったら\nPR", contains="PR")

    def test_ad_tag_accepted(self):
        self.assertTrue(self._v("【広告】転職の悩み\n本文"))

    def test_url_blocked_in_main_post(self):
        self.assertBlocked("PR｜本文\nhttps://example.com", contains="URL")
        self.assertBlocked("朝の投稿 www.example.com", "empathy", contains="URL")

    def test_url_allowed_in_reply(self):
        self.assertTrue(self._v("PR｜まとめはこちら\nhttps://example.com", "reply"))

    def test_ng_words_fullwidth(self):
        self.assertBlocked("PR｜内定率１００％の方法", contains="100%")
        self.assertBlocked("PR｜満足度ｎｏ．１のサービス", contains="No.1")

    def test_ad_only_words_not_applied_to_empathy(self):
        self.assertTrue(self._v("今日は必ず定時で帰る、と決める朝", "empathy"))
        self.assertBlocked("PR｜必ず年収が上がる", contains="必ず")

    def test_offer_specific_ng(self):
        self.assertBlocked("PR｜年収1000万確実な求人", contains="年収1000万確実")

    def test_fake_experience_blocked_unless_used(self):
        self.assertBlocked("PR｜実はこのサービスを使ってみたら…", contains="体験談")
        self.assertTrue(self._v("PR｜実はこのサービスを使ってみたら…", used_offer_ids=["x:1"]))

    def test_length_limit(self):
        self.assertBlocked("PR｜" + "あ" * 480, contains="文字")

    def test_multiple_problems_reported_together(self):
        with self.assertRaises(PostValidationError) as ctx:
            self._v("転職は絶対内定\nhttps://example.com")
        self.assertGreaterEqual(len(ctx.exception.problems), 3)


class RotationTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        self.offers = [_offer("a", "c1"), _offer("b", "c2"), _offer("c", "c1")]

    def _hist(self, posted: dict[str, int], cats: list[str] | None = None) -> dict:
        return {
            "offer_last_posted": {k: (self.now - timedelta(days=d)).isoformat() for k, d in posted.items()},
            "recent_categories": cats or [],
        }

    def test_skips_offers_within_cooldown(self):
        hist = self._hist({"a": 1, "b": 2})
        chosen, info = select_offer(self.offers, hist, cooldown_days=7, now=self.now, rng=random.Random(0))
        self.assertEqual(chosen["offer_id"], "c")
        self.assertFalse(info["cooldown_relaxed"])

    def test_relaxes_to_oldest_when_all_in_cooldown(self):
        hist = self._hist({"a": 1, "b": 5, "c": 3})
        chosen, info = select_offer(self.offers, hist, cooldown_days=7, now=self.now)
        self.assertEqual(chosen["offer_id"], "b")
        self.assertTrue(info["cooldown_relaxed"])

    def test_reposts_after_cooldown(self):
        hist = self._hist({"a": 8, "b": 1, "c": 2})
        chosen, _ = select_offer(self.offers, hist, cooldown_days=7, now=self.now)
        self.assertEqual(chosen["offer_id"], "a")

    def test_avoids_same_category_in_a_row(self):
        hist = self._hist({}, cats=["c1"])
        for seed in range(10):
            chosen, _ = select_offer(self.offers, hist, now=self.now, rng=random.Random(seed))
            self.assertEqual(chosen["offer_id"], "b")

    def test_inactive_offers_ignored(self):
        offers = [dict(_offer("a", "c1"), active=False), _offer("b", "c2")]
        chosen, _ = select_offer(offers, self._hist({}), now=self.now)
        self.assertEqual(chosen["offer_id"], "b")

    def test_pick_topic_avoids_recent(self):
        for seed in range(10):
            self.assertEqual(pick_topic(["x", "y", "z"], ["x", "y"], rng=random.Random(seed)), "z")

    def test_pick_topic_uses_oldest_when_all_recent(self):
        """テーマを使い切っても、直前と同じものではなく最も間隔が空いたものを選ぶ。"""
        self.assertEqual(pick_topic(["x", "y", "z"], ["y", "x", "z", "x"], cooldown_count=14), "y")

    def test_relaxed_rotation_is_even(self):
        """全件クールダウン中でも、別カテゴリの1件だけが1日おきに出ない。"""
        hist = self._hist({"a": 1, "b": 2, "c": 3}, cats=["c1"])
        chosen, _ = select_offer(self.offers, hist, cooldown_days=7, now=self.now)
        self.assertEqual(chosen["offer_id"], "c")



class ListingTest(unittest.TestCase):
    def test_pending_offer_is_listed_but_not_postable(self):
        pending = {"offer_id": "a8:x", "service_name": "テスト", "affiliate_url": "", "active": True}
        self.assertTrue(is_listed(pending))
        self.assertFalse(is_postable(pending))

    def test_inactive_offer_is_hidden(self):
        offer = {"offer_id": "a8:y", "service_name": "テスト", "affiliate_url": "https://px.a8.net/x", "active": False}
        self.assertFalse(is_listed(offer))
        self.assertFalse(is_postable(offer))


if __name__ == "__main__":
    unittest.main()


class InfoPagesTest(unittest.TestCase):
    def test_contact_methods_without_personal_email(self):
        from info_pages import _contact_body, _privacy_body, _about_body
        persona = {"name": "わきも｜元車営業→ITコンサル", "threads_handle": "@x", "threads_url": "https://www.threads.com/@x",
                   "real_experience_notes": ["営業をした", "b", "c", "d", "内部メモ"]}
        site = {"title": "比較メモ", "url": "https://example.github.io/", "asp_names": ["A8.net"]}
        contact = _contact_body(persona, site)
        self.assertIn("https://www.threads.com/@x", contact)
        self.assertNotIn("@gmail", contact)
        self.assertNotIn("フォームを開く", contact)
        site["contact_form_url"] = "https://forms.gle/abc"
        self.assertIn("https://forms.gle/abc", _contact_body(persona, site))
        self.assertIn("Cookie", _privacy_body(persona, site))
        about = _about_body(persona, site)
        self.assertIn("わきも", about)
        self.assertIn("営業をした", about)
        self.assertNotIn("内部メモ", about)
        self.assertNotIn("元車営業", about.split("運営者</dt>")[1].split("</dd>")[0])
