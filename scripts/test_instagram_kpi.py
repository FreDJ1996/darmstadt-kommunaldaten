"""Offline regression tests for the Instagram collector and public aggregate."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_instagram_kpi as ig


class InstagramTests(unittest.TestCase):
    def test_extract_and_merge(self):
        stamp = 1672529400  # 2022-12-31 23:30 UTC
        item = dict(code="aa", taken_at=stamp, caption={"text": "Neue Caption"})
        node = dict(shortcode="aa", taken_at_timestamp=stamp, edge_media_to_caption={
            "edges": [{"node": {"text": "Original"}}]})
        graphql = {"graphql": {"user": {"edge_owner_to_timeline_media": {"edges": [{"node": node}]}}}}
        self.assertEqual(ig.extract_posts_from_payload(graphql), [dict(
            shortcode="aa", date="2023-01-01", url="https://www.instagram.com/p/aa/", caption="Original")])
        ai = dict(shortcode="bb", taken_at=stamp, accessibility_caption="AI generated")
        payload = [graphql, {"items": [item, dict(item, caption=None), ai, dict(code="incomplete")]}]
        rows = ig.extract_posts_from_payload(payload)
        self.assertEqual([(r["shortcode"], r["caption"]) for r in rows], [("aa", "Neue Caption"), ("bb", "")])

    def test_all_people_and_handles(self):
        for key, person in ig.PEOPLE.items():
            for alias in ig.HANDLES[key]:
                with self.subTest(alias=alias):
                    people, _ = ig.count_caption(person["name"] + " @" + alias.upper())
                    self.assertEqual(people, {key: 2})
        self.assertFalse(ig.count_caption("@hannobenzfan @holger.kloetzner.team mail@hannobenz.de")[0])
        self.assertEqual(ig.count_caption("OB Benz, @hannobenz und @holger.kloetzner.")[0],
                         {"hanno_benz": 2, "holger_kloetzner": 1})
        self.assertEqual(ig.count_caption("Photovoltaik 230 Volt Volt-Meter")[1], 0)
        self.assertEqual(ig.count_caption("Volt, @voltdarmstadt #voltdarmstadt")[1], 3)

    def test_aggregate_and_export_privacy(self):
        rows = [dict(shortcode=f"test_{i}", url=f"https://www.instagram.com/p/test_{i}/",
                     date=day, caption=caption) for i, (day, caption) in enumerate([
            ("2023-01-01", "Besuch von @hannobenz und Hanno Benz im Rathaus."),
            ("2023-01-02", "Heute mit @holger.kloetzner, #voltdarmstadt und OB Benz."),
            ("2023-02-01", "Barbara Akdeniz trifft Volt."),
            ("2024-01-01", "Auf dem Dach entsteht Photovoltaik.")])]
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            raw = data / "raw.json"
            ig.write_json(raw, rows + rows[:1])
            with patch.object(ig, "DATA", data), patch("builtins.print"):
                ig.main(["--input", str(raw), "--export-kpi"])
            serialized = (data / "instagram_summary.json").read_text()
        for row in rows:
            for field in ("shortcode", "caption", "url"):
                self.assertNotIn(row[field], serialized)
        d = json.loads(serialized)
        self.assertEqual(d["overview"], dict(post_count=4, posts_with_any_dezernent=3,
            ob_posts=2, non_ob_posts=2, ob_exclusive_posts=1, non_ob_exclusive_posts=1,
            both_ob_and_non_ob_posts=1, ob_share_of_dezernent_posts=2/3, ob_share_of_all_posts=.5,
            volt_posts=2, volt_with_kloetzner_posts=1, volt_without_kloetzner_posts=1, volt_mentions=2))
        self.assertEqual(d["date_range"], dict(min="2023-01-01", max="2024-01-01"))
        self.assertEqual(d["by_year"][0], dict(year="2023", post_count=3, ob_posts=2, non_ob_posts=2, volt_posts=2))
        self.assertEqual([r["month"] for r in d["by_month"]], ["2023-01", "2023-02", "2024-01"])
        self.assertEqual(d["by_month"][1]["volt_without_kloetzner_posts"], 1)
        ob = next(p for p in d["by_person"] if p["person_id"] == "hanno_benz")
        self.assertEqual((ob["posts"], ob["mentions"], ob["exclusive_posts"], ob["share_of_dezernent_posts"]),
                         (2, 3, 1, 2/3))

    def test_ob_comparison_eras(self):
        rows = [
            dict(shortcode="jp1", url="https://www.instagram.com/p/jp1/", date="2020-05-10",
                 caption="OB Jochen Partsch und @obpartsch auf Termin."),
            dict(shortcode="jp2", url="https://www.instagram.com/p/jp2/", date="2023-06-23",
                 caption="Barbara Akdeniz eröffnet Ausstellung."),
            dict(shortcode="hb1", url="https://www.instagram.com/p/hb1/", date="2023-06-24",
                 caption="Oberbürgermeister Hanno Benz übernimmt Amtsgeschäfte."),
        ]
        summary = ig.build_summary(rows)
        jp = summary["ob_comparison"]["jochen_partsch"]
        hb = summary["ob_comparison"]["hanno_benz"]
        self.assertEqual((jp["post_count"], jp["ob_posts"], jp["jochen_partsch_posts"], jp["months_covered"]), (2, 1, 1, 2))
        self.assertEqual((hb["post_count"], hb["ob_posts"], hb["hanno_benz_posts"], hb["months_covered"]), (1, 1, 1, 1))
        self.assertEqual(jp["ob_share_of_dezernent_posts"], 0.5)
        self.assertEqual(hb["ob_share_of_dezernent_posts"], 1.0)

    def test_empty_export(self):
        summary = ig.build_summary([])
        self.assertEqual(summary["post_count"], 0)
        self.assertIsNone(summary["overview"]["ob_share_of_dezernent_posts"])
        self.assertEqual(summary["by_month"], [])
