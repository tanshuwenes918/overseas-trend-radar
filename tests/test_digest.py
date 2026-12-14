import argparse
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import main as report


TZ = ZoneInfo("Asia/Shanghai")


def item(title, link, section="politics", source_key="bbc_world", source_name="BBC World", score=10):
    return report.NewsItem(
        source_key=source_key,
        source_name=source_name,
        section=section,
        title=title,
        link=link,
        summary="A reported development with a concrete outcome.",
        published_at=datetime(2026, 12, 13, 18, tzinfo=TZ),
        priority=80,
        tag="政治",
        score=score,
        business_score=1,
    )


class WindowAndScheduleTests(unittest.TestCase):
    def test_window_is_the_48_hours_before_the_morning_cutoff(self):
        report_dt = datetime(2026, 12, 14, 9, 20, tzinfo=TZ)
        self.assertTrue(report.is_item_in_report_window(datetime(2026, 12, 13, 12, tzinfo=TZ), report_dt))
        self.assertTrue(report.is_item_in_report_window(datetime(2026, 12, 12, 9, 20, tzinfo=TZ), report_dt))
        self.assertFalse(report.is_item_in_report_window(datetime(2026, 12, 12, 9, 19, tzinfo=TZ), report_dt))
        self.assertFalse(report.is_item_in_report_window(datetime(2026, 12, 14, 9, 21, tzinfo=TZ), report_dt))
        self.assertFalse(report.is_item_in_report_window(None, report_dt))

    def test_schedule_before_cutoff_belongs_to_the_previous_day(self):
        args = argparse.Namespace(date=None, timezone="Asia/Shanghai")
        early = datetime(2026, 12, 14, 0, 28, tzinfo=TZ)
        with patch.object(report, "current_datetime", return_value=early), \
             patch.dict("os.environ", {"GITHUB_EVENT_NAME": "schedule"}):
            resolved = report.resolve_report_datetime(args)
        self.assertEqual(resolved.date().isoformat(), "2026-12-13")
        self.assertEqual((resolved.hour, resolved.minute), (9, 20))

    def test_schedule_after_cutoff_uses_the_same_beijing_date(self):
        args = argparse.Namespace(date=None, timezone="Asia/Shanghai")
        late = datetime(2026, 12, 13, 22, 29, tzinfo=TZ)
        with patch.object(report, "current_datetime", return_value=late), \
             patch.dict("os.environ", {"GITHUB_EVENT_NAME": "schedule"}):
            resolved = report.resolve_report_datetime(args)
        self.assertEqual(resolved.date().isoformat(), "2026-12-13")

    def test_manual_run_before_cutoff_still_uses_today(self):
        args = argparse.Namespace(date=None, timezone="Asia/Shanghai")
        early = datetime(2026, 12, 14, 0, 28, tzinfo=TZ)
        with patch.object(report, "current_datetime", return_value=early), \
             patch.dict("os.environ", {"GITHUB_EVENT_NAME": "workflow_dispatch"}):
            resolved = report.resolve_report_datetime(args)
        self.assertEqual(resolved.date().isoformat(), "2026-12-14")


class StoryMemoryTests(unittest.TestCase):
    def test_same_story_is_kept_once_and_remembered_across_days(self):
        sections = report.empty_report_sections()
        sections["head_releases"] = [item("New album arrives", "https://example.invalid/album?utm=1", "head_releases", "billboard", "Billboard", 20)]
        sections["politics"] = [
            item("New album arrives", "https://example.invalid/album", "politics", "bbc_world", "BBC World", 5),
            item("Summit opens in Brussels", "https://example.invalid/summit", "politics", "france24", "France 24", 9),
        ]
        state = {"covered_stories": []}
        notes = report.dedupe_sections(sections, state, report.date(2026, 12, 14))
        self.assertEqual(len(sections["head_releases"]), 1)
        self.assertEqual([entry.title for entry in sections["politics"]], ["Summit opens in Brussels"])
        self.assertTrue(any("同日重复" in note for note in notes))
        report.remember_covered_stories(state, sections, report.date(2026, 12, 14))
        again = report.empty_report_sections()
        again["politics"] = [item("Summit opens in Brussels", "https://example.invalid/summit", "politics", "france24", "France 24")]
        notes = report.dedupe_sections(again, state, report.date(2026, 12, 15))
        self.assertEqual(again["politics"], [])
        self.assertTrue(any("已报道" in note for note in notes))

    def test_politics_keeps_international_items_when_us_wires_dominate(self):
        us = [
            item(f"White House item {index}", f"https://example.invalid/us/{index}", "politics", "the_hill", "The Hill", 50 - index)
            for index in range(4)
        ]
        world = [
            item("EU treaty vote", "https://example.invalid/eu", "politics", "france24", "France 24", 40),
            item("Brazil election ruling", "https://example.invalid/br", "politics", "bbc_latin_america", "BBC Latin America", 30),
        ]
        picked = report.balance_politics(us + world)
        us_count = sum(1 for entry in picked if entry.source_key in report.US_POLITICS_SOURCES)
        self.assertLessEqual(us_count, 2)
        self.assertGreaterEqual(len(picked) - us_count, 2)

    def test_similar_headlines_count_as_one_story(self):
        sections = report.empty_report_sections()
        sections["head_releases"] = [
            item(
                "Slayyyter makes her SNL debut with Brand New Chanel and Crank",
                "https://example.invalid/a",
                "head_releases", "billboard", "Billboard", 30,
            ),
            item(
                "Watch Slayyyter play Brand New Chanel and Crank on Saturday Night Live debut",
                "https://example.invalid/b",
                "head_releases", "nme", "NME", 20,
            ),
        ]
        notes = report.dedupe_sections(sections, {"covered_stories": []}, report.date(2026, 12, 14))
        self.assertEqual(len(sections["head_releases"]), 1)
        self.assertTrue(any("同日重复" in note for note in notes))

    def test_sent_dates_survive_a_later_delivery(self):
        state = {}
        report.record_delivery(state, "2026-12-11", "2026-12-11T09:20:00+08:00")
        report.record_delivery(state, "2026-12-12", "2026-12-12T09:20:00+08:00")
        self.assertTrue(report.delivery_already_sent(state, "2026-12-11"))
        self.assertTrue(report.delivery_already_sent(state, "2026-12-12"))
        self.assertFalse(report.delivery_already_sent(state, "2026-12-13"))


class TranslationCleanupTests(unittest.TestCase):
    def test_polish_removes_stray_quotes_and_ellipsis(self):
        raw = "「乔·卡纳汉」承认他写了“G20”的剧本…"
        cleaned = report.polish_chinese_text(raw, headline=True)
        self.assertNotIn("「", cleaned)
        self.assertNotIn("」", cleaned)
        self.assertNotIn("“", cleaned)
        self.assertNotIn("”", cleaned)
        self.assertNotIn("…", cleaned)
        self.assertIn("乔·卡纳汉", cleaned)
        self.assertIn("G20", cleaned)

    def test_polish_keeps_work_title_brackets(self):
        cleaned = report.polish_chinese_text("麦当娜发布了专辑《Confessions II》。", headline=False)
        self.assertIn("《Confessions II》", cleaned)
        self.assertTrue(cleaned.endswith("。"))

    def test_garbled_or_untranslated_text_is_rejected(self):
        self.assertEqual(report.chinese_text_problems("John Summit mocks Charli"), "中文过少")
        self.assertEqual(report.chinese_text_problems("「名字」被引号包住了这里还有很多中文"), "残留引号或省略号")
        self.assertEqual(report.chinese_text_problems(""), "空文本")

    def test_rss_lead_is_used_instead_of_a_menu_excerpt(self):
        entry = item("Charli XCX reflects on 2026", "https://example.invalid/c", "head_releases", "nme", "NME")
        entry.summary = (
            "Charli XCX has reflected on her experiences in 2026, taking another dig at John Summit "
            "following their recent disagreement over the Grammys."
        )
        entry.article_excerpt = "Menu Search Subscribe News Features Reviews " + ("Menu " * 20)
        lead = report.summary_source_text(entry)
        self.assertIn("disagreement over the Grammys", lead)
        self.assertNotIn("Menu", lead)

    def test_bond_casting_stories_are_the_same_story(self):
        sections = report.empty_report_sections()
        sections["culture_art"] = [
            item(
                "Denis Villeneuve explains why he wants to direct the next James Bond film",
                "https://example.invalid/bond-1",
                "culture_art", "variety_film", "Variety Film", 30,
            ),
            item(
                "Robert Pattinson James Bond casting praised by Christina Ricci",
                "https://example.invalid/bond-2",
                "culture_art", "variety_film", "Variety Film", 20,
            ),
        ]
        notes = report.dedupe_sections(sections, {"covered_stories": []}, report.date(2026, 12, 14))
        self.assertEqual(len(sections["culture_art"]), 1)
        self.assertTrue(any("同日重复" in note for note in notes))

    def test_headline_keeps_billboard_200(self):
        headline = report.trim_headline("Don Toliver 凭借《NITROUS》第二次登上 Billboard 200 榜首")
        self.assertIn("200", headline)
        self.assertNotIn("20…", headline)


class CardFormatTests(unittest.TestCase):
    def test_news_line_has_bold_title_factual_body_and_source_link(self):
        entry = item("Artist announces a new album", "https://example.invalid/news", "head_releases", "billboard", "Billboard")
        entry.cn_title = "艺人宣布新专辑"
        entry.cn_summary = "该艺人宣布新专辑将于六月发行，共 12 首歌。发行日会影响当周歌单和推荐位。"
        lines = report.section_item_lines(entry, "standard")
        rendered = "\n".join(lines)
        self.assertIn("**艺人宣布新专辑**", rendered)
        self.assertIn("12 首歌", rendered)
        self.assertIn("Billboard · [原文](https://example.invalid/news)", rendered)


if __name__ == "__main__":
    unittest.main()
