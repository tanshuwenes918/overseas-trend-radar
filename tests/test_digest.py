import argparse
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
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

    def test_schedule_after_midnight_still_files_the_missed_morning(self):
        args = argparse.Namespace(date=None, timezone="Asia/Shanghai")
        crossed = datetime(2026, 12, 16, 0, 40, tzinfo=TZ)
        with patch.object(report, "current_datetime", return_value=crossed), \
             patch.dict("os.environ", {"GITHUB_EVENT_NAME": "schedule"}):
            resolved = report.resolve_report_datetime(args)
        self.assertEqual(resolved.date().isoformat(), "2026-12-15")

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

    def test_committed_archive_counts_as_sent_and_a_missing_day_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp)
            with patch.object(report, "ARCHIVE_DIR", archive):
                self.assertFalse(report.delivery_already_sent({}, "2026-12-15"))
                self.assertFalse(report.delivery_already_sent({}, "2026-12-16"))
                path = archive / "2026" / "12" / "2026-12-15.md"
                path.parent.mkdir(parents=True)
                path.write_text("海外舆情日报 · 2026-12-15\n", encoding="utf-8")
                (archive / "schedule-keepalive.txt").write_text("2026-12-16T00:00:00Z\n", encoding="utf-8")
                self.assertTrue(report.delivery_already_sent({}, "2026-12-15"))
                self.assertFalse(report.delivery_already_sent({}, "2026-12-16"))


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

    def test_menu_page_is_not_used_as_the_summary(self):
        entry = item("Charli XCX reflects on 2026", "https://example.invalid/c", "head_releases", "nme", "NME")
        entry.summary = (
            "Charli XCX has reflected on her experiences in 2026, taking another dig at John Summit "
            "following their recent disagreement over the Grammys."
        )
        entry.article_excerpt = "Menu Search Subscribe News Features Reviews " + ("Menu " * 20)
        self.assertEqual(report.summary_source_text(entry), "")

    def test_extraction_prefers_the_article_that_matches_the_headline(self):
        html = """
        <article><p>Travis Barker and others mourned Journey drummer Deen Castronovo after his death in a long unrelated obituary about a different musician and a different band.</p></article>
        <article><p>Lemmy Kilmister's ashes will be kept at Cherry Bar in Melbourne, the venue announced on Sunday after a public ceremony for fans.</p></article>
        """
        paragraphs = report.extract_article_paragraphs(html, "Lemmy Kilmister ashes to rest at Cherry Bar in Melbourne")
        self.assertTrue(paragraphs)
        self.assertIn("Cherry Bar", paragraphs[0])
        self.assertNotIn("Castronovo", paragraphs[0])

    def test_unrelated_headline_in_the_same_page_is_skipped(self):
        html = """
        <article>
          <p>Travis Barker, Sammy Hagar and Jason Bonham paid tribute after Journey drummer Deen Castronovo died, a different Billboard story.</p>
          <p>Slayyyter made her Saturday Night Live debut this weekend and her song Brand New Chanel entered the Billboard Hot 100 for the first time.</p>
        </article>
        """
        paragraphs = report.extract_article_paragraphs(html, "Slayyyter SNL debut Brand New Chanel Hot 100")
        self.assertTrue(paragraphs)
        self.assertIn("Saturday Night Live", paragraphs[0])
        self.assertNotIn("Castronovo", " ".join(paragraphs))

    def test_related_headlines_are_cut_out_of_the_body(self):
        html = """
        <article>
          <p>Lemmy Kilmister's ashes will be kept at Cherry Bar in Melbourne, the venue announced on Sunday. Related Travis Barker paid tribute to a different drummer after another death.</p>
          <p>Melbourne will be the first Australian stop for Lemmy Forever, placing portions of Kilmister's ashes in the places that mattered most to him.</p>
        </article>
        """
        paragraphs = report.extract_article_paragraphs(html, "Lemmy Kilmister ashes Cherry Bar Melbourne")
        joined = " ".join(paragraphs)
        self.assertIn("Cherry Bar", joined)
        self.assertNotIn("Travis Barker", joined)

    def test_caption_is_not_treated_as_the_article_body(self):
        html = """
        <article class="promo"><p>Photo by Kevin Mazur/Getty Images at the Met Gala, caption only.</p></article>
        <article>
          <p>Madonna shares a 35 minute megamix of her latest album.</p>
          <p>READ MORE: a review of the same album with no new facts for this story at all.</p>
          <p>The continuous DJ mix, produced with Stuart Price, was posted as a free download on Tuesday for playlist editors.</p>
        </article>
        """
        paragraphs = report.extract_article_paragraphs(html)
        self.assertTrue(paragraphs)
        self.assertNotIn("Getty", " ".join(paragraphs))
        self.assertIn("Stuart Price", paragraphs[0])

    def test_body_lead_skips_the_rss_dek(self):
        entry = item("Madonna shares a megamix", "https://example.invalid/m", "head_releases", "nme", "NME")
        entry.summary = "Madonna shares a 35 minute megamix of her latest album."
        entry.article_excerpt = (
            "Madonna shares a 35 minute megamix of her latest album. "
            "Madonna posted the mix for playlist editors on Friday, "
            "giving streaming teams a long edit they can test on the homepage."
        )
        lead = report.summary_source_text(entry)
        self.assertIn("playlist editors", lead)
        self.assertNotIn("35 minute megamix", lead)

    def test_near_copy_of_the_dek_is_rejected(self):
        dek = "Landr向其他发行商的艺人开放公平交易训练分成，艺人可授权作品并分享未来收入"
        result = {
            "items": [{
                "id": "item_1",
                "cn_title": "短标题已经足够",
                "summary_zh": dek,
            }]
        }
        valid, issues = report.validated_enrichment(result, {"item_1"}, {"item_1": dek})
        self.assertEqual(valid, {})
        self.assertIn("导语", issues["item_1"])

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
    def test_news_item_is_headline_detail_and_linked_source(self):
        entry = item("Artist announces a new album", "https://example.invalid/news", "head_releases", "billboard", "Billboard")
        entry.cn_title = "艺人｜宣布六月新专辑"
        entry.cn_summary = "新专辑共十二首歌，发行日会影响当周歌单和首页推荐位。"
        lines = report.section_item_lines(entry, "standard")
        self.assertEqual(lines[0], "• 艺人｜宣布六月新专辑")
        self.assertIn("十二首", lines[1])
        self.assertNotIn("宣布六月新专辑", lines[1])
        self.assertEqual(lines[2], "来源：[Billboard](https://example.invalid/news)")
        rendered = report.render_news_items([entry])
        self.assertIn("**• 艺人｜宣布六月新专辑**", rendered)
        self.assertNotIn("原文", rendered)
        self.assertNotIn("查看详情", rendered)

    def test_share_bar_and_mid_sentence_openings_are_rejected(self):
        self.assertTrue(report.key_line_problems("请重试封面图片后，普京仍在峰会上否认俄罗斯入侵乌克兰的说法"))
        self.assertIn("句子残缺", report.key_line_problems("他的持续影响力提醒我们，艺术表达可以帮助更多听众感到被接纳和重视"))
        cleaned = report.strip_page_chrome(
            "Rosalía will premiere a concert film of the LUX tour. Share on WhatsApp Copy link 2 hours ago"
        )
        self.assertIn("concert film", cleaned)
        self.assertNotIn("WhatsApp", cleaned)

    def test_empty_summary_is_omitted(self):
        entry = item("Artist announces a new album", "https://example.invalid/news", "head_releases", "billboard", "Billboard")
        entry.cn_summary = ""
        self.assertEqual(report.section_item_lines(entry, "standard"), [])

    def test_classic_card_is_valid_for_the_custom_bot(self):
        entry = item("Artist announces a new album", "https://example.invalid/news", "head_releases", "billboard", "Billboard")
        entry.cn_title = "艺人｜宣布六月新专辑"
        entry.cn_summary = "新专辑共十二首歌，发行日会影响当周歌单和首页推荐位。"
        blank = item("No summary", "https://example.invalid/blank", "head_releases", "billboard", "Billboard")
        sections = report.empty_report_sections()
        sections["head_releases"] = [blank, entry]
        payload = report.build_card_payload(
            datetime(2026, 12, 14, 9, 20, tzinfo=TZ),
            sections,
            {"today": [], "week": [], "advance": []},
            [],
            notice="本期为直接翻译版。",
        )
        self.assertEqual(report.card_structure_errors(payload), [])
        card = payload["card"]
        self.assertNotIn("schema", card)
        self.assertNotIn("body", card)
        self.assertEqual(card["header"]["template"], "blue")
        self.assertEqual(card["header"]["title"]["content"], "海外舆情日报 · 2026-12-14")
        elements = card["elements"]
        self.assertEqual([element["tag"] for element in elements], ["markdown"])
        markdown = elements[0]["content"]
        self.assertNotIn("\n\n", markdown)
        self.assertTrue(markdown.startswith("**🎵 头部发行**\n"))
        self.assertIn("**• 艺人｜宣布六月新专辑**", markdown)
        self.assertIn("来源：[Billboard](https://example.invalid/news)", markdown)
        self.assertNotIn("运营建议", markdown)
        self.assertNotIn("同一事件不跨栏目", markdown)
        self.assertNotIn("原文", markdown)
        self.assertNotIn("查看详情", markdown)
        self.assertNotIn("example.invalid/blank", markdown)
        self.assertLess(len(json.dumps(payload, ensure_ascii=False).encode("utf-8")), 30000)
        simplified = report.simplified_card_payload(payload)
        self.assertEqual(report.card_structure_errors(simplified), [])
        self.assertEqual(simplified["card"]["elements"][0]["tag"], "div")
        self.assertEqual(simplified["card"]["elements"][0]["text"]["tag"], "lark_md")

    def test_items_in_one_section_have_no_blank_line(self):
        def entry(title, link):
            row = item(title, link, "head_releases", "billboard", "Billboard")
            row.cn_title = title
            row.cn_summary = "新专辑共十二首歌，发行日会影响当周歌单和首页推荐位。"
            return row
        sections = report.empty_report_sections()
        sections["head_releases"] = [
            entry("艺人甲｜宣布六月新专辑", "https://example.invalid/a"),
            entry("艺人乙｜公布巡演首站", "https://example.invalid/b"),
        ]
        sections["politics"] = [
            item("A leader comments on a summit", "https://example.invalid/p", "politics", "bbc", "BBC"),
        ]
        sections["politics"][0].cn_title = "领导人｜回应峰会批评"
        sections["politics"][0].cn_summary = "这是峰会第一天的回应，用来说明双方都要同意才能收场。"
        payload = report.build_card_payload(
            datetime(2026, 12, 15, 9, 20, tzinfo=TZ),
            sections,
            {"today": [], "week": [], "advance": []},
            [],
        )
        elements = payload["card"]["elements"]
        self.assertEqual([element["tag"] for element in elements], ["markdown", "hr", "markdown"])
        head = elements[0]["content"]
        self.assertNotIn("\n\n", head)
        self.assertEqual(head.count("来源："), 2)
        self.assertIn("**• 艺人甲｜宣布六月新专辑**\n", head)
        self.assertNotIn("节庆", head)
        self.assertNotIn("运营建议", "\n".join(element.get("content", "") for element in elements if element["tag"] == "markdown"))
        priced = report.build_card_payload(
            datetime(2026, 12, 15, 9, 20, tzinfo=TZ),
            sections,
            {"today": [], "week": [], "advance": []},
            [{"service": "Spotify", "before": ["$10.99"], "after": ["$11.99"], "link": "https://example.invalid/price"}],
        )
        priced_text = "\n".join(
            element.get("content", "") for element in priced["card"]["elements"] if element["tag"] == "markdown"
        )
        self.assertNotIn("订阅价格", priced_text)
        self.assertNotIn("example.invalid/price", priced_text)


if __name__ == "__main__":
    unittest.main()
