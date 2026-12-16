#!/usr/bin/env python3
from __future__ import annotations

import argparse
import concurrent.futures
import copy
import hashlib
import html
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
STATE_PATH = DATA_DIR / "state.json"
DEFAULT_TIMEZONE = "Asia/Shanghai"
DEFAULT_REPORT_HOUR = int(os.environ.get("REPORT_HOUR", "9"))
DEFAULT_REPORT_MINUTE = int(os.environ.get("REPORT_MINUTE", "20"))
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TRANSLATION_CACHE_LOCK = threading.Lock()
REMOTE_TRANSLATION_ENABLED = os.environ.get("ENABLE_REMOTE_TRANSLATION", "1").lower() in {
    "1",
    "true",
    "yes",
}
ENGLISH_OUTPUT_MODE = os.environ.get("ENGLISH_OUTPUT_MODE", "").lower() in {
    "1",
    "true",
    "yes",
}
DEEPL_API_KEY = os.environ.get("DEEPL_API_KEY", "").strip()
DEEPL_API_URL = os.environ.get("DEEPL_API_URL", "https://api-free.deepl.com/v2/translate")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", os.environ.get("LLM_API_KEY", "")).strip()
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", os.environ.get("LLM_BASE_URL", "")).strip()
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", os.environ.get("LLM_MODEL", "")).strip()
OPENAI_TIMEOUT = int(os.environ.get("OPENAI_TIMEOUT", "45"))
ARTICLE_EXCERPT_LIMIT = 1400


SECTION_TITLES = {
    "head_releases": "头部发行",
    "music_ai_industry": "AI·产业动向",
    "music_news": "补位音乐资讯",
    "holiday_events": "节庆预警",
    "social_trends": "社媒热点",
    "culture_art": "文化·艺术界",
    "politics": "国际政坛",
    "ops_suggestions": "运营建议",
}

SECTION_HEADINGS = {
    "head_releases": "🎵 头部发行",
    "music_ai_industry": "🤖 AI·产业动向",
    "social_trends": "📱 社媒热点",
    "culture_art": "🎭 文化·艺术界",
    "politics": "🌐 国际政坛",
    "holiday_events": "📅 节庆预警",
    "ops_suggestions": "💡 运营建议",
}

KEY_LINE_MIN_CJK = 20
KEY_LINE_MAX_CJK = 80
FEISHU_CARD_BYTE_LIMIT = 28000


REPORT_SECTION_ORDER = [
    "head_releases",
    "music_ai_industry",
    "social_trends",
    "culture_art",
    "politics",
    "holiday_events",
    "ops_suggestions",
]


SECTION_LIMITS = {
    "head_releases": 6,
    "music_news": 8,
    "music_ai_industry": 6,
    "social_trends": 6,
    "culture_art": 6,
    "politics": 6,
    "ops_suggestions": 0,  # 由 generate_action_plan 填充，不走 RSS 通道
}


SECTION_MIN_COUNTS = {
    "head_releases": 3,
    "music_ai_industry": 3,  # 新增：确保 AI 产业动向每天至少 3 条
    "social_trends": 3,
    "culture_art": 3,  # 从 2 提升到 3
    "politics": 3,
}


SECTION_MIN_BUSINESS_SCORES = {
    "head_releases": 3.0,
    "music_ai_industry": 1.0,  # 从 3.0 降低，放宽 AI 产业动向入选门槛
    "social_trends": 1.0,
    "culture_art": 1.0,
    "politics": 0.0,  # 政治新闻直接放行，不要求业务相关
}


MAX_REPORT_ITEMS = 36
COVERED_STORY_DAYS = 14
US_POLITICS_SOURCES = frozenset({"the_hill", "npr_politics", "ap_politics"})
ARCHIVE_DIR = BASE_DIR / "archive"


COUNTRY_NAMES = {
    "GB": "英国",
    "FR": "法国",
    "DE": "德国",
    "IT": "意大利",
    "ES": "西班牙",
    "ID": "印度尼西亚",
    "PH": "菲律宾",
    "MY": "马来西亚",
    "US": "美国",
    "CA": "加拿大",
    "AU": "澳大利亚",
    "NZ": "新西兰",
    "JP": "日本",
    "KR": "韩国",
    "IN": "印度",
    "TH": "泰国",
    "VN": "越南",
    "SG": "新加坡",
    "BR": "巴西",
    "MX": "墨西哥",
    "AR": "阿根廷",
    "CO": "哥伦比亚",
    "CL": "智利",
    "PE": "秘鲁",
    "NG": "尼日利亚",
    "ZA": "南非",
    "EG": "埃及",
    "KE": "肯尼亚",
    "GH": "加纳",
    "SA": "沙特阿拉伯",
    "AE": "阿联酋",
    "TR": "土耳其",
    "PL": "波兰",
    "NL": "荷兰",
    "SE": "瑞典",
    "NO": "挪威",
    "DK": "丹麦",
    "FI": "芬兰",
    "PT": "葡萄牙",
    "UA": "乌克兰",
    "RO": "罗马尼亚",
    "HU": "匈牙利",
    "CZ": "捷克",
    "AT": "奥地利",
    "CH": "瑞士",
    "BE": "比利时",
    "GR": "希腊",
    "IL": "以色列",
    "PK": "巴基斯坦",
    "BD": "孟加拉国",
}


HEAD_RELEASE_INCLUDE = [
    "single",
    "song",
    "track",
    "album",
    "ep",
    "lp",
    "mixtape",
    "music video",
    "video",
    "visual",
    "teaser",
    "trailer",
    "out now",
    "released",
    "release",
    "pre-order",
    "preorder",
    "pre-save",
    "presave",
    "debut",
    "tour",
    "tour dates",
    "festival",
    "lineup",
    "live show",
    "live performance",
    "live debut",
    "premiere",
    "setlist",
    "playlist",
    "listening party",
    "listening experience",
]

HEAD_RELEASE_EXCLUDE = [
    "financial result",
    "buyback",
    "acquire",
    "acquisition",
    "deal",
    "publishing deal",
    "distribution partnership",
    "partnership",
    "appoints",
    "appointed",
    "elevated",
    "evp",
    "earnings",
    "podcast",
    "initiative",
    "foundation",
    "school",
    "conference call",
    "share buyback",
    "quarter",
    "revenue",
    "investor",
    "documentary",
]

HEAD_RELEASE_MEDIA_INCLUDE = [
    "new album",
    "album",
    "single",
    "new song",
    "music video",
    "video",
    "mv",
    "visual",
    "release date",
    "out now",
    "drops",
    "drop",
    "release",
    "releases",
    "announces",
    "announce",
    "coming",
    "debut",
    "teaser",
    "trailer",
    "pre-save",
    "tour",
    "tour dates",
    "festival",
    "lineup",
    "live show",
    "live performance",
    "live debut",
    "premiere",
    "setlist",
    "playlist",
    "listening party",
    "listening experience",
]

HEAD_RELEASE_PRIORITY_ARTISTS = [
    "sabrina carpenter",
    "lady gaga",
    "olivia rodrigo",
    "doechii",
    "billie eilish",
    "dua lipa",
    "taylor swift",
    "the weeknd",
    "bad bunny",
    "karol g",
    "drake",
    "ariana grande",
    "post malone",
    "kendrick lamar",
    "travis scott",
    "bts",
    "jennie",
    "rihanna",
    "ed sheeran",
    "coldplay",
    "shakira",
    "harry styles",
    "rosalia",
    "morgan wallen",
    "charli xcx",
    "the strokes",
    "iceage",
]

SOCIAL_KEYWORDS = [
    "meme",
    "viral",
    "tiktok",
    "instagram",
    "youtube",
    "challenge",
    "creator",
    "trend",
    "fandom",
    "stan",
    "reels",
    "shorts",
    "celebrity",
    "concert",
    "drama",
    "beef",
    "feud",
    "cancel",
    "controversy",
    "backlash",
    "reaction",
    "reddit",
    "twitter",
    "x.com",
    "going viral",
    "fan",
    "debate",
    "discourse",
    "cringe",
    "wholesome",
    "ratio",
]

AI_INDUSTRY_KEYWORDS = [
    "ai",
    "artificial intelligence",
    "music tech",
    "streaming",
    "subscription",
    "pricing",
    "price",
    "royalty",
    "rights",
    "licensing",
    "audio",
    "distribution",
    "platform",
    "catalog",
    "startup",
    "generator",
]

# Tech and culture feeds are full of general AI stories. Keep items that touch
# music, film, or the creator business, and leave the rest out of this section.
CONTENT_AI_KEYWORDS = [
    "music",
    "song",
    "audio",
    "streaming",
    "spotify",
    "copyright",
    "royalty",
    "creator",
    "label",
    "artist",
    "catalog",
    "youtube",
    "tiktok",
    "hollywood",
    "film",
    "films",
    "movie",
    "movies",
    "studio",
    "soundtrack",
    "deepfake",
    "voice clone",
    "music video",
]

ASIA_MUSIC_KEYWORDS = [
    "music",
    "song",
    "album",
    "single",
    "tour",
    "concert",
    "festival",
    "comeback",
    "debut",
    "chart",
    "k-pop",
    "j-pop",
    "idol",
    "billboard",
]

POLITICS_KEYWORDS = [
    "president",
    "prime minister",
    "election",
    "congress",
    "senate",
    "parliament",
    "supreme court",
    "war",
    "ukraine",
    "tariff",
    "immigration",
    "nato",
    "white house",
    "eu",
    "minister",
    "government",
    "policy",
    "diplomacy",
    "summit",
    "sanctions",
    "military",
    "conflict",
    "ceasefire",
    "protest",
    "referendum",
    "vote",
    "law",
    "legislation",
    "court",
    "ruling",
    "treaty",
    "un",
    "united nations",
    "crisis",
    "invasion",
    "nuclear",
    "allies",
    "bilateral",
    "geopolitics",
    "cabinet",
    "governor",
    "mayor",
    "diplomat",
    "foreign",
    "g7",
    "g20",
    "imf",
    "world bank",
    "opec",
    "trump",
    "biden",
    "macron",
    "modi",
    "putin",
    "xi",
]

CULTURE_KEYWORDS = [
    "film",
    "movie",
    "cinema",
    "theater",
    "theatre",
    "tv",
    "series",
    "showrunner",
    "streaming series",
    "festival",
    "cannes",
    "sundance",
    "venice",
    "berlin",
    "toronto",
    "tribeca",
    "sxsw",
    "locarno",
    "miffest",
    "soccer",
    "football",
    "art",
    "artist",
    "gallery",
    "museum",
    "exhibition",
    "installation",
    "contemporary art",
    "trailer",
    "teaser",
    "adaptation",
    "prequel",
    "sequel",
    "remake",
    "reboot",
    "documentary",
    "animation",
    "anime",
    "horror",
    "sci-fi",
    "fantasy",
    "director",
    "filmmaker",
    "actor",
    "actress",
    "cast",
    "screenwriter",
    "producer",
    "auteur",
    "franchise",
    "video game adaptation",
    "letterboxd",
    "soundtrack",
    "score",
    "composer",
    "box office",
]

EL_PAIS_CULTURE_KEYWORDS = CULTURE_KEYWORDS + [
    "música",
    "musica",
    "canción",
    "cancion",
    "disco",
    "discos",
    "cine",
    "película",
    "pelicula",
    "concierto",
    "cantante",
    "álbum",
    "album",
]


BUSINESS_CORE_KEYWORDS = [
    "ai music",
    "ai-generated",
    "aigc",
    "generative ai",
    "artificial intelligence",
    "music video",
    "ai video",
    "text-to-video",
    "suno",
    "udio",
    "runway",
    "pika",
    "luma",
    "kling",
    "elevenlabs",
    "stability ai",
    "openai",
    "virtual artist",
    "virtual idol",
    "avatar",
    "remix",
    "cover",
    "soundtrack",
    "film score",
    "sync",
    "tiktok",
    "reels",
    "shorts",
    "viral",
    "challenge",
    "meme",
    "creator",
    "ugc",
    "streaming",
    "subscription",
    "royalty",
    "rights",
    "licensing",
    "copyright",
    "distribution",
    "spotify",
    "youtube",
    "soundcloud",
    "bandlab",
    "distrokid",
    "tunecore",
]


VANSO_RELEVANCE_KEYWORDS = [
    "mood",
    "ambient",
    "playlist",
    "short-form",
    "short audio",
    "music app",
    "streaming",
    "discovery",
    "distribution",
    "creator",
    "independent artist",
    "fan",
    "fandom",
]


VIZASOUND_RELEVANCE_KEYWORDS = [
    "ai song",
    "song generator",
    "music generator",
    "ai music video",
    "music video",
    "video generator",
    "virtual performer",
    "contest",
    "competition",
    "award",
    "live stream",
    "youtube premiere",
    "episode",
]


LOW_VALUE_KEYWORDS = [
    "restaurant",
    "bill",
    "airport",
    "crime",
    "lawsuit against",
    "divorce",
    "dating",
    "red carpet",
    "box office",
    "soccer transfer",
    "stock market",
    "wordle",
    "crossword",
]


SOCIAL_FUN_KEYWORDS = [
    "viral",
    "meme",
    "reaction",
    "debate",
    "discourse",
    "fan edit",
    "fandom",
    "stan",
    "parody",
    "joke",
    "easter egg",
    "trend",
    "challenge",
    "remix",
]


CULTURE_FUN_KEYWORDS = [
    "film",
    "movie",
    "cinema",
    "tv",
    "series",
    "streaming series",
    "trailer",
    "teaser",
    "adaptation",
    "prequel",
    "sequel",
    "remake",
    "reboot",
    "horror",
    "sci-fi",
    "fantasy",
    "animation",
    "anime",
    "director",
    "filmmaker",
    "actor",
    "actress",
    "cast",
    "screenwriter",
    "producer",
    "auteur",
    "franchise",
    "video game adaptation",
    "letterboxd",
    "festival",
    "cannes",
    "sundance",
    "venice",
    "berlin",
    "toronto",
    "tribeca",
    "sxsw",
    "locarno",
    "art",
    "artist",
    "gallery",
    "museum",
    "exhibition",
    "installation",
    "contemporary art",
    "documentary",
    "youth culture",
    "fashion",
    "visual",
    "soundtrack",
    "score",
    "composer",
]


CONTENT_NOISE_MARKERS = [
    "skip to main content",
    "jump to content",
    "open navigation menu",
    "newsletter",
    "search search",
    "menu menu",
    "javascript",
    "your browser appears to have javascript disabled",
    "access to this page has been denied",
    "$refs.firstmenuitem.focus",
    "crossword",
    "wordle",
    "sign up",
    "open menu",
]


HOLIDAY_VALUE_KEYWORDS = [
    # 原有节日
    "father",
    "mother",
    "valentine",
    "halloween",
    "christmas",
    "new year",
    "thanksgiving",
    "easter",
    "dragon boat",
    "mid-autumn",
    "labor",
    "youth",
    "music",
    "carnival",
    "eid",
    "ramadan",
    "diwali",
    # 新增：各类解放日/独立日/民族节日
    "independence",
    "liberation",
    "national",
    "republic",
    "revolution",
    "freedom",
    "unity",
    "solidarity",
    "remembrance",
    "memorial",
    "victory",
    "armistice",
    "reconciliation",
    # 新增：宗教与文化节日
    "holi",
    "dussehra",
    "pongal",
    "vesak",
    "buddha",
    "eid al",
    "muharram",
    "mawlid",
    "rosh hashana",
    "yom kippur",
    "hanukkah",
    "passover",
    "pentecost",
    "ascension",
    "corpus christi",
    "assumption",
    "all saints",
    "all souls",
    "epiphany",
    "orthodox",
    "lantern",
    "songkran",
    "thaipusam",
    "wesak",
    "loy krathong",
    "nyepi",
    "galungan",
    "waisak",
    "onam",
    "pongal",
    "vijayadashami",
    "navaratri",
    # 新增：体育/文化大事
    "world cup",
    "olympic",
    "carnival",
    "mardi gras",
    "oktoberfest",
    "bonfire",
    "pride",
    "heritage",
    "culture",
    "arts",
    "spring",
    "harvest",
    "autumn",
    "summer",
    "winter",
    "festival",
    "bank holiday",
    "public holiday",
    "day off",
    "holiday",
    # 补充：非英语国家节日名称关键词（英西法德意/墨菲马葡巴）
    "saint",
    "st",
    "san",
    "nationale",
    "festa",
    "fête",
    "boyne",
    "día",
    "jour",
    "feast",
]


@dataclass(frozen=True)
class FeedSource:
    key: str
    name: str
    url: str
    section: str
    max_age_days: int
    max_items: int
    priority: int
    include_keywords: tuple[str, ...] = ()
    exclude_keywords: tuple[str, ...] = ()
    freshness_hours: int = 48


@dataclass
class NewsItem:
    source_key: str
    source_name: str
    section: str
    title: str
    link: str
    summary: str
    published_at: datetime | None
    priority: int
    tag: str
    score: float
    business_score: float = 0.0
    score_reasons: list[str] | None = None
    cn_summary: str = ""
    article_excerpt: str = ""
    cn_title: str = ""
    why_it_matters: str = ""
    market_hint: str = ""
    action_hint: str = ""
    risk_note: str = ""
    translation_verified: bool = False
    translation_error: str = ""


@dataclass
class ReportHealth:
    report_date: str
    mode: str = "normal"
    stage: str = "starting"
    delivery: str = "not_attempted"
    llm_failures: dict[str, str] = field(default_factory=dict)
    llm_warnings: dict[str, str] = field(default_factory=dict)
    llm_protocols: dict[str, str] = field(default_factory=dict)
    translation_failures: list[dict[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TranslationResult:
    text: str
    verified: bool
    error: str = ""


def error_reason(exc: Exception) -> str:
    """Describe failures without logging request URLs, headers or credentials."""
    if isinstance(exc, LLMOutputError):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        hints = {
            401: "认证失败，请检查 API Key",
            403: "访问被拒绝，请检查权限",
            404: "接口或模型不存在，请检查地址和模型名",
            429: "限流或额度不足，请检查配额",
        }
        return f"HTTP {exc.code}：{hints.get(exc.code, '接口请求失败')}"
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return "请求超时"
    if isinstance(exc, urllib.error.URLError):
        return "网络连接失败，请检查服务可用性"
    if isinstance(exc, (json.JSONDecodeError, ValueError, TypeError, KeyError, IndexError)):
        return "返回内容为空、格式错误或缺少必要字段"
    return f"请求异常（{type(exc).__name__}）"


def write_run_status(health: ReportHealth, diagnostics: list[str]) -> None:
    ensure_data_dir()
    (DATA_DIR / "run_status.json").write_text(
        json.dumps(asdict(health), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (DATA_DIR / "diagnostics.json").write_text(
        json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def finish_run(health: ReportHealth, diagnostics: list[str], exit_code: int) -> int:
    write_run_status(health, diagnostics)
    summary = (
        f"报告日期：{health.report_date}\n"
        f"生成模式：{health.mode}；环节：{health.stage}；发送状态：{health.delivery}\n"
    )
    for stage, protocol in health.llm_protocols.items():
        summary += f"LLM {stage}：{protocol}\n"
    for stage, reason in health.llm_failures.items():
        summary += f"LLM {stage}：{reason}\n"
    for stage, reason in health.llm_warnings.items():
        summary += f"LLM {stage}提示：{reason}\n"
    for note in health.notes:
        summary += f"备注：{note}\n"
    for error in health.errors:
        summary += f"失败原因：{error}\n"
    print("\n运行结果：\n" + summary)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as output:
            output.write("```text\n" + summary + "```\n")
    return exit_code


def llm_failed(health: ReportHealth, diagnostics: list[str], stage: str, reason: str) -> None:
    health.llm_failures[stage] = reason
    diagnostics.append(f"LLM {stage}失败：{reason}")


class FeishuReceiptError(ValueError):
    pass


class FeishuRejected(ValueError):
    pass


def validate_feishu_response(response: Any) -> None:
    if not isinstance(response, dict):
        raise FeishuReceiptError("飞书回执格式错误")
    codes = [response[key] for key in ("code", "StatusCode") if key in response]
    if not codes:
        raise FeishuReceiptError("飞书回执缺少业务状态码")
    if any(type(code) not in (int, str) or str(code) != "0" for code in codes):
        safe_codes = [str(code) if re.fullmatch(r"-?\d{1,10}", str(code)) else "invalid" for code in codes]
        raise FeishuRejected(f"飞书拒绝消息，业务状态码：{','.join(safe_codes)}；请检查机器人设置")


LLM_STAGE_NAMES = {
    "item_enrichment": "新闻摘要加工",
    "editorial_selection": "新闻精选",
}


def direct_translation_notice(health: ReportHealth) -> str:
    stages = "、".join(LLM_STAGE_NAMES.get(stage, stage) for stage in health.llm_failures)
    return (
        f"本期为直接翻译版。模型的{stages or '加工'}未完成，要点由正文归纳。"
    )


def deliver_payload(payload: dict[str, Any], webhook: str | None, health: ReportHealth) -> int:
    if not webhook:
        health.delivery = "not_attempted"
        health.errors.append("缺少 FEISHU_WEBHOOK_URL，未尝试发送")
        return 2
    attempts = [payload]
    if payload.get("msg_type") == "interactive":
        attempts.append(simplified_card_payload(payload))
        attempts.append(plain_text_payload(payload))
    last_rejection: FeishuRejected | None = None
    for index, attempt in enumerate(attempts):
        try:
            response = post_json(webhook, attempt)
            validate_feishu_response(response)
        except FeishuRejected as exc:
            last_rejection = exc
            continue
        except urllib.error.HTTPError as exc:
            health.delivery = "failed"
            health.errors.append(f"飞书 HTTP {exc.code}，请维护人检查机器人和服务状态")
            return 3
        except (FeishuReceiptError, ValueError, TypeError, urllib.error.URLError,
                http.client.HTTPException, TimeoutError, OSError) as exc:
            health.delivery = "unconfirmed"
            health.errors.append("飞书发送结果未确认：" + error_reason(exc) + "；请先核对群内消息再决定补跑")
            return 3
        if index == 1:
            health.notes.append("飞书拒绝卡片后，已改用精简卡片发送")
        elif index == 2:
            health.notes.append("飞书拒绝卡片后，已改用纯文本发送")
        health.delivery = "sent"
        return 0
    health.delivery = "rejected"
    health.errors.append(str(last_rejection or "飞书拒绝消息"))
    return 3


FEED_SOURCES = [
    FeedSource(
        key="sony",
        name="Sony Music",
        url="https://www.sonymusic.com/feed/",
        section="head_releases",
        max_age_days=2,
        max_items=3,
        priority=100,
        include_keywords=tuple(HEAD_RELEASE_INCLUDE),
        exclude_keywords=tuple(HEAD_RELEASE_EXCLUDE),
    ),
    FeedSource(
        key="warner",
        name="Warner Music Group",
        url="https://www.wmg.com/news/category/press-release/feed/",
        section="head_releases",
        max_age_days=3,
        max_items=3,
        priority=95,
        include_keywords=tuple(HEAD_RELEASE_INCLUDE),
        exclude_keywords=tuple(HEAD_RELEASE_EXCLUDE),
    ),
    FeedSource(
        key="guardian_music",
        name="The Guardian Music",
        url="https://www.theguardian.com/music/rss",
        section="music_news",
        max_age_days=2,
        max_items=3,
        priority=86,
    ),
    FeedSource(
        key="billboard",
        name="Billboard",
        url="https://www.billboard.com/feed/",
        section="music_news",
        max_age_days=2,
        max_items=4,
        priority=90,
    ),
    FeedSource(
        key="billboard_head_release",
        name="Billboard",
        url="https://www.billboard.com/feed/",
        section="head_releases",
        max_age_days=3,
        max_items=4,
        priority=84,
        include_keywords=tuple(HEAD_RELEASE_MEDIA_INCLUDE),
        exclude_keywords=tuple(HEAD_RELEASE_EXCLUDE),
    ),
    FeedSource(
        key="rolling_stone",
        name="Rolling Stone",
        url="https://www.rollingstone.com/music/music-news/feed/",
        section="music_news",
        max_age_days=2,
        max_items=3,
        priority=88,
    ),
    FeedSource(
        key="rolling_stone_head_release",
        name="Rolling Stone",
        url="https://www.rollingstone.com/music/music-news/feed/",
        section="head_releases",
        max_age_days=3,
        max_items=3,
        priority=82,
        include_keywords=tuple(HEAD_RELEASE_MEDIA_INCLUDE),
        exclude_keywords=tuple(HEAD_RELEASE_EXCLUDE),
    ),
    FeedSource(
        key="pitchfork",
        name="Pitchfork",
        url="https://pitchfork.com/feed/feed-news/rss",
        section="music_news",
        max_age_days=2,
        max_items=3,
        priority=85,
    ),
    FeedSource(
        key="pitchfork_head_release",
        name="Pitchfork",
        url="https://pitchfork.com/feed/feed-news/rss",
        section="head_releases",
        max_age_days=3,
        max_items=3,
        priority=80,
        include_keywords=tuple(HEAD_RELEASE_MEDIA_INCLUDE),
        exclude_keywords=tuple(HEAD_RELEASE_EXCLUDE),
    ),
    FeedSource(
        key="nme_music_head_release",
        name="NME Music",
        url="https://www.nme.com/news/music/feed",
        section="head_releases",
        max_age_days=3,
        max_items=4,
        priority=78,
        include_keywords=tuple(HEAD_RELEASE_MEDIA_INCLUDE),
        exclude_keywords=tuple(HEAD_RELEASE_EXCLUDE),
    ),
    FeedSource(
        key="stereogum_head_release",
        name="Stereogum",
        url="https://www.stereogum.com/feed/",
        section="head_releases",
        max_age_days=3,
        max_items=4,
        priority=76,
        include_keywords=tuple(HEAD_RELEASE_MEDIA_INCLUDE),
        exclude_keywords=tuple(HEAD_RELEASE_EXCLUDE),
    ),
    FeedSource(
        key="consequence_music_head_release",
        name="Consequence Music",
        url="https://consequence.net/category/music/feed/",
        section="head_releases",
        max_age_days=3,
        max_items=4,
        priority=74,
        include_keywords=tuple(HEAD_RELEASE_MEDIA_INCLUDE),
        exclude_keywords=tuple(HEAD_RELEASE_EXCLUDE),
    ),
    FeedSource(
        key="brooklynvegan_head_release",
        name="BrooklynVegan",
        url="https://www.brooklynvegan.com/feed/",
        section="head_releases",
        max_age_days=3,
        max_items=4,
        priority=72,
        include_keywords=tuple(HEAD_RELEASE_MEDIA_INCLUDE),
        exclude_keywords=tuple(HEAD_RELEASE_EXCLUDE),
    ),
    FeedSource(
        key="freshhiphoprnb_head_release",
        name="FreshHipHopR&B",
        url="https://freshhiphoprnb.com/feed/",
        section="head_releases",
        max_age_days=3,
        max_items=4,
        priority=70,
        include_keywords=tuple(HEAD_RELEASE_MEDIA_INCLUDE),
        exclude_keywords=tuple(HEAD_RELEASE_EXCLUDE),
    ),
    FeedSource(
        key="mbw",
        name="Music Business Worldwide",
        url="https://www.musicbusinessworldwide.com/feed/",
        section="music_ai_industry",
        max_age_days=3,
        max_items=4,
        priority=90,
        include_keywords=tuple(AI_INDUSTRY_KEYWORDS),
    ),
    FeedSource(
        key="techcrunch_ai",
        name="TechCrunch AI",
        url="https://techcrunch.com/category/artificial-intelligence/feed/",
        section="music_ai_industry",
        max_age_days=3,
        max_items=3,
        priority=80,
        include_keywords=tuple(CONTENT_AI_KEYWORDS),
    ),
    FeedSource(
        key="verge_ai",
        name="The Verge AI",
        url="https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
        section="music_ai_industry",
        max_age_days=3,
        max_items=3,
        priority=80,
        include_keywords=tuple(CONTENT_AI_KEYWORDS),
    ),
    FeedSource(
        key="daily_dot",
        name="Daily Dot",
        url="https://dailydot.com/unclick/feed",
        section="social_trends",
        max_age_days=3,
        max_items=3,
        priority=80,
        include_keywords=tuple(SOCIAL_KEYWORDS),
    ),
    FeedSource(
        key="variety_film",
        name="Variety Film",
        url="https://variety.com/v/film/feed/",
        section="culture_art",
        max_age_days=3,
        max_items=3,
        priority=75,
        include_keywords=tuple(CULTURE_KEYWORDS),
    ),
    FeedSource(
        key="deadline_film",
        name="Deadline Film",
        url="https://deadline.com/v/film/feed/",
        section="culture_art",
        max_age_days=3,
        max_items=4,
        priority=78,
        include_keywords=tuple(CULTURE_KEYWORDS),
    ),
    FeedSource(
        key="deadline_tv",
        name="Deadline TV",
        url="https://deadline.com/v/tv/feed/",
        section="culture_art",
        max_age_days=3,
        max_items=3,
        priority=74,
        include_keywords=tuple(CULTURE_KEYWORDS),
    ),
    FeedSource(
        key="thr_movies",
        name="The Hollywood Reporter Movies",
        url="https://www.hollywoodreporter.com/c/movies/feed/",
        section="culture_art",
        max_age_days=3,
        max_items=4,
        priority=76,
        include_keywords=tuple(CULTURE_KEYWORDS),
    ),
    FeedSource(
        key="thr_tv",
        name="The Hollywood Reporter TV",
        url="https://www.hollywoodreporter.com/c/tv/feed/",
        section="culture_art",
        max_age_days=3,
        max_items=3,
        priority=72,
        include_keywords=tuple(CULTURE_KEYWORDS),
    ),
    FeedSource(
        key="indiewire_film",
        name="IndieWire Film",
        url="https://www.indiewire.com/c/film/feed/",
        section="culture_art",
        max_age_days=3,
        max_items=4,
        priority=74,
        include_keywords=tuple(CULTURE_KEYWORDS),
    ),
    FeedSource(
        key="guardian_film",
        name="The Guardian Film",
        url="https://www.theguardian.com/film/rss",
        section="culture_art",
        max_age_days=3,
        max_items=3,
        priority=70,
        include_keywords=tuple(CULTURE_KEYWORDS),
    ),
    FeedSource(
        key="nme_film",
        name="NME Film",
        url="https://www.nme.com/film/feed",
        section="culture_art",
        max_age_days=3,
        max_items=3,
        priority=68,
        include_keywords=tuple(CULTURE_KEYWORDS),
    ),
    FeedSource(
        key="hyperallergic",
        name="Hyperallergic",
        url="https://hyperallergic.com/rss",
        section="culture_art",
        max_age_days=3,
        max_items=3,
        priority=66,
        include_keywords=tuple(CULTURE_KEYWORDS),
    ),
    FeedSource(
        key="the_hill",
        name="The Hill",
        url="https://thehill.com/feed/?feed=partnerfeed-news-feed&format=rss",
        section="politics",
        max_age_days=2,
        max_items=3,
        priority=82,
        include_keywords=tuple(POLITICS_KEYWORDS),
    ),
    FeedSource(
        key="npr_politics",
        name="NPR Politics",
        url="https://feeds.npr.org/1001/rss.xml",
        section="politics",
        max_age_days=2,
        max_items=3,
        priority=80,
        include_keywords=tuple(POLITICS_KEYWORDS),
    ),
    FeedSource(
        key="bbc_world",
        name="BBC World",
        url="https://feeds.bbci.co.uk/news/world/rss.xml",
        section="politics",
        max_age_days=2,
        max_items=4,
        priority=87,
        include_keywords=tuple(POLITICS_KEYWORDS),
    ),
    FeedSource(
        key="guardian_world",
        name="The Guardian World",
        url="https://www.theguardian.com/world/rss",
        section="politics",
        max_age_days=2,
        max_items=3,
        priority=82,
        include_keywords=tuple(POLITICS_KEYWORDS),
    ),
    # ── 社媒热点新信源 ──────────────────────────────────────
    FeedSource(
        key="buzzfeed_news",
        name="BuzzFeed News",
        url="https://www.buzzfeed.com/celeb.xml",
        section="social_trends",
        max_age_days=2,
        max_items=3,
        priority=78,
        include_keywords=tuple(SOCIAL_KEYWORDS),
    ),
    FeedSource(
        key="mashable_social",
        name="Mashable",
        url="https://mashable.com/feeds/rss/all",
        section="social_trends",
        max_age_days=2,
        max_items=3,
        priority=76,
        include_keywords=tuple(SOCIAL_KEYWORDS),
    ),
    FeedSource(
        key="variety_digital",
        name="Variety Digital",
        url="https://variety.com/v/digital/feed/",
        section="social_trends",
        max_age_days=2,
        max_items=3,
        priority=74,
        include_keywords=tuple(SOCIAL_KEYWORDS),
    ),
    FeedSource(
        key="knowyourmeme",
        name="Know Your Meme",
        url="https://knowyourmeme.com/memes/all.rss",
        section="social_trends",
        max_age_days=2,
        max_items=3,
        priority=80,
    ),
    FeedSource(
        key="tmz",
        name="TMZ",
        url="https://www.tmz.com/rss.xml",
        section="social_trends",
        max_age_days=2,
        max_items=3,
        priority=70,
        include_keywords=tuple(SOCIAL_KEYWORDS),
    ),
    FeedSource(
        key="remezcla",
        name="Remezcla",
        url="https://remezcla.com/feed/",
        section="music_news",
        max_age_days=2,
        max_items=3,
        priority=84,
    ),
    FeedSource(
        key="billboard_latin",
        name="Billboard Latin",
        url="https://www.billboard.com/c/music/latin/feed/",
        section="music_news",
        max_age_days=2,
        max_items=3,
        priority=88,
    ),
    FeedSource(
        key="djmag",
        name="DJ Mag",
        url="https://djmag.com/feed",
        section="music_news",
        max_age_days=2,
        max_items=2,
        priority=74,
    ),
    FeedSource(
        key="lemonde_music",
        name="Le Monde Musiques",
        url="https://www.lemonde.fr/musiques/rss_full.xml",
        section="music_news",
        max_age_days=2,
        max_items=2,
        priority=76,
    ),
    FeedSource(
        key="the_fader",
        name="The Fader",
        url="https://www.thefader.com/feed",
        section="music_news",
        max_age_days=2,
        max_items=2,
        priority=78,
    ),
    FeedSource(
        key="aljazeera",
        name="Al Jazeera",
        url="https://www.aljazeera.com/xml/rss/all.xml",
        section="politics",
        max_age_days=2,
        max_items=3,
        priority=90,
        include_keywords=tuple(POLITICS_KEYWORDS),
    ),
    FeedSource(
        key="dw_world",
        name="DW",
        url="https://rss.dw.com/rdf/rss-en-world",
        section="politics",
        max_age_days=2,
        max_items=3,
        priority=86,
        include_keywords=tuple(POLITICS_KEYWORDS),
    ),
    FeedSource(
        key="france24",
        name="France 24",
        url="https://www.france24.com/en/rss",
        section="politics",
        max_age_days=2,
        max_items=3,
        priority=86,
        include_keywords=tuple(POLITICS_KEYWORDS),
    ),
    FeedSource(
        key="bbc_latin_america",
        name="BBC Latin America",
        url="https://feeds.bbci.co.uk/news/world/latin_america/rss.xml",
        section="politics",
        max_age_days=2,
        max_items=3,
        priority=88,
        include_keywords=tuple(POLITICS_KEYWORDS),
    ),
    FeedSource(
        key="guardian_americas",
        name="The Guardian Americas",
        url="https://www.theguardian.com/world/americas/rss",
        section="politics",
        max_age_days=2,
        max_items=2,
        priority=80,
        include_keywords=tuple(POLITICS_KEYWORDS),
    ),
    FeedSource(
        key="el_pais_cultura",
        name="El País Cultura",
        url="https://feeds.elpais.com/mrss-s/pages/ep/site/elpais.com/section/cultura/portada",
        section="culture_art",
        max_age_days=2,
        max_items=3,
        priority=82,
        include_keywords=tuple(EL_PAIS_CULTURE_KEYWORDS),
    ),
    FeedSource(
        key="soompi",
        name="Soompi",
        url="https://www.soompi.com/feed",
        section="music_news",
        max_age_days=2,
        max_items=3,
        priority=82,
        include_keywords=tuple(ASIA_MUSIC_KEYWORDS),
    ),
    FeedSource(
        key="music_ally",
        name="Music Ally",
        url="https://musically.com/feed/",
        section="music_ai_industry",
        max_age_days=3,
        max_items=3,
        priority=86,
        include_keywords=("music", "tiktok", "spotify", "label", "streaming", "copyright", "royalty", "ai", "artist", "song", "album"),
        freshness_hours=72,
    ),
    FeedSource(
        key="cmu",
        name="Complete Music Update",
        url="https://completemusicupdate.com/feed/",
        section="music_ai_industry",
        max_age_days=3,
        max_items=3,
        priority=86,
        include_keywords=("music", "label", "streaming", "copyright", "royalty", "spotify", "tiktok", "artist", "song", "album", "publisher"),
        freshness_hours=72,
    ),
    FeedSource(
        key="spotify_newsroom",
        name="Spotify Newsroom",
        url="https://newsroom.spotify.com/feed/",
        section="music_ai_industry",
        max_age_days=3,
        max_items=2,
        priority=84,
        freshness_hours=72,
    ),
    FeedSource(
        key="rs_en_espanol",
        name="Rolling Stone en Español",
        url="https://es.rollingstone.com/feed/",
        section="music_news",
        max_age_days=3,
        max_items=3,
        priority=80,
        include_keywords=("music", "música", "musica", "album", "álbum", "canción", "cancion", "tour", "concierto", "festival"),
        freshness_hours=72,
    ),
    FeedSource(
        key="social_media_today",
        name="Social Media Today",
        url="https://www.socialmediatoday.com/feeds/news/",
        section="social_trends",
        max_age_days=3,
        max_items=3,
        priority=74,
        include_keywords=("tiktok", "instagram", "youtube", "creator", "algorithm", "meta", "facebook", "twitter", "influencer", "content"),
        freshness_hours=72,
    ),
]


PRICE_TRACKERS = [
    {
        "key": "spotify_us",
        "name": "Spotify Premium (US)",
        "url": "https://www.spotify.com/us/premium/",
        "source_url": "https://www.spotify.com/us/premium/",
        "plans": ["Individual", "Student", "Duo", "Family"],
    },
    {
        "key": "apple_music_us",
        "name": "Apple Music (US)",
        "url": "https://www.apple.com/apple-music/",
        "source_url": "https://www.apple.com/apple-music/",
        "plans": ["Individual", "Student", "Family", "Voice"],
    },
    {
        "key": "amazon_music_us",
        "name": "Amazon Music Unlimited (US)",
        "url": "https://www.amazon.com/music/unlimited",
        "source_url": "https://www.amazon.com/music/unlimited",
        "plans": ["Individual", "Student", "Family", "Prime"],
    },
]


HOLIDAY_COUNTRIES = [
    # 仅关注以下 10 个国家的节庆预警
    "GB", "ES", "FR", "DE", "IT",       # 英西法德意
    "MX", "PH", "MY", "PT", "BR",       # 墨西哥、菲律宾、马来西亚、葡萄牙、巴西
]


def ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_state() -> dict[str, Any]:
    ensure_data_dir()
    if not STATE_PATH.exists():
        return {
            "price_snapshots": {},
            "translation_cache": {},
            "article_cache": {},
            "llm_cache": {},
            "delivery": {},
            "covered_stories": [],
        }
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        state.setdefault("price_snapshots", {})
        state.setdefault("translation_cache", {})
        state.setdefault("article_cache", {})
        state.setdefault("llm_cache", {})
        state.setdefault("delivery", {})
        state.setdefault("covered_stories", [])
        return state
    except (json.JSONDecodeError, OSError):
        return {
            "price_snapshots": {},
            "translation_cache": {},
            "article_cache": {},
            "llm_cache": {},
            "delivery": {},
            "covered_stories": [],
        }


def cap_mapping(mapping: dict[str, Any], limit: int = 800) -> None:
    extra = len(mapping) - limit
    if extra <= 0:
        return
    for key in list(mapping)[:extra]:
        mapping.pop(key, None)


def save_state(state: dict[str, Any]) -> None:
    ensure_data_dir()
    for key in ("translation_cache", "article_cache", "llm_cache"):
        cache = state.get(key)
        if isinstance(cache, dict):
            cap_mapping(cache)
    STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def decode_web_text(raw: bytes, declared_charset: str | None = None) -> str:
    candidates: list[str] = []
    if declared_charset:
        candidates.append(declared_charset)
    candidates.extend(["utf-8", "utf-8-sig", "cp1252", "latin-1"])

    seen: set[str] = set()
    ranked: list[tuple[tuple[int, int, int], str]] = []
    for encoding in candidates:
        normalized = encoding.lower().strip()
        if normalized in seen:
            continue
        seen.add(normalized)
        try:
            text = raw.decode(normalized, errors="replace")
        except LookupError:
            continue
        mojibake_penalty = sum(text.count(marker) for marker in ("鈥", "锟", "Ã", "â", "Â"))
        replacement_penalty = text.count("\ufffd")
        cjk_bonus = -len(re.findall(r"[\u4e00-\u9fff]", text))
        ranked.append(((mojibake_penalty, replacement_penalty, cjk_bonus), text))

    if not ranked:
        return raw.decode("utf-8", errors="replace")
    ranked.sort(key=lambda item: item[0])
    return ranked[0][1]


def fetch_text(url: str, timeout: int = 8) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xml,text/xml,application/rss+xml,*/*",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            raw = response.read()
            return decode_web_text(raw, charset)
    except urllib.error.URLError:
        result = subprocess.run(
            [
                "curl",
                "-L",
                "-sS",
                "--compressed",
                "--connect-timeout",
                str(min(timeout, 4)),
                "--max-time",
                str(timeout),
                url,
            ],
            capture_output=True,
            timeout=timeout,
            check=True,
        )
        return decode_web_text(result.stdout, "utf-8")


def post_json(
    url: str,
    payload: dict[str, Any],
    timeout: int = 20,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = headers or {}
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json; charset=utf-8",
            **headers,
        },
        method="POST",
    )
    # Do not retry POSTs automatically: a lost receipt does not mean the server
    # did not accept the message. In particular, retrying Feishu can double-send.
    with urllib.request.urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return json.loads(response.read().decode(charset, errors="replace"))


def truncate_text(text: str, max_len: int) -> str:
    cleaned = normalize_whitespace(text)
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


def normalize_title_key(text: str) -> str:
    normalized = normalize_whitespace(text).lower()
    normalized = re.sub(r"\([^)]*\)", " ", normalized)
    normalized = re.sub(r"\[[^\]]*\]", " ", normalized)
    normalized = re.sub(r"\s*[-|:]\s*(billboard|rolling stone|pitchfork|variety|spotify|tiktok|youtube).*$", "", normalized)
    normalized = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", normalized)
    return normalize_whitespace(normalized)


def is_item_in_report_window(
    item_dt: datetime | None, report_dt: datetime, *, hours: int = 48,
) -> bool:
    """Keep items published within `hours` before the 09:20 Beijing cutoff."""
    if item_dt is None:
        return False
    local_dt = item_dt.astimezone(report_dt.tzinfo)
    return report_dt - timedelta(hours=hours) <= local_dt <= report_dt


def current_datetime(tz: timezone | ZoneInfo) -> datetime:
    return datetime.now(tz)


def report_archive_path(report_date_str: str) -> Path | None:
    try:
        report_date = date.fromisoformat(report_date_str)
    except ValueError:
        return None
    return ARCHIVE_DIR / f"{report_date.year:04d}" / f"{report_date.month:02d}" / f"{report_date.isoformat()}.md"


def archived_report_exists(report_date_str: str) -> bool:
    """A committed archive is the durable record of a send, including one made outside Actions."""
    path = report_archive_path(report_date_str)
    if path is None or not path.is_file():
        return False
    try:
        return path.stat().st_size > 0
    except OSError:
        return False


def delivery_already_sent(state: dict[str, Any], report_date_str: str) -> bool:
    delivery = state.get("delivery") or {}
    if delivery.get("last_sent_date") == report_date_str:
        return True
    sent_dates = delivery.get("sent_dates") or []
    if isinstance(sent_dates, list) and report_date_str in sent_dates:
        return True
    return archived_report_exists(report_date_str)


def record_delivery(state: dict[str, Any], report_date_str: str, sent_at: str) -> None:
    delivery = state.setdefault("delivery", {})
    sent_dates = [item for item in delivery.get("sent_dates") or [] if isinstance(item, str)]
    if report_date_str not in sent_dates:
        sent_dates.append(report_date_str)
    delivery["sent_dates"] = sent_dates[-90:]
    delivery["last_sent_date"] = report_date_str
    delivery["last_sent_at"] = sent_at


def llm_is_configured() -> bool:
    return bool(OPENAI_API_KEY and OPENAI_BASE_URL and OPENAI_MODEL)


def llm_endpoint_candidates() -> list[tuple[str, str]]:
    """Honor an explicit endpoint; only bare service roots gain /v1."""
    base_url = OPENAI_BASE_URL.strip().rstrip("/")
    if not base_url:
        return []
    if not re.match(r"^https?://", base_url, flags=re.I):
        base_url = "https://" + base_url
    parts = urllib.parse.urlsplit(base_url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.query or parts.fragment:
        raise ValueError("Invalid model endpoint")
    if parts.username or parts.password:
        raise ValueError("Credentials must be passed in headers")
    path = parts.path.rstrip("/")
    if path.endswith("/responses"):
        prefix = path[:-len("/responses")]
        protocols = ["responses", "chat"]
    elif path.endswith("/chat/completions"):
        prefix = path[:-len("/chat/completions")]
        protocols = ["chat", "responses"]
    else:
        prefix = path or "/v1"
        protocols = ["responses", "chat"]
    api_style = os.environ.get("LLM_API_STYLE", "auto").strip().lower()
    if api_style not in {"auto", "chat", "responses"}:
        raise LLMOutputError("LLM_API_STYLE 必须是 auto、chat 或 responses")
    if api_style != "auto":
        protocols = [api_style]
    suffixes = {"chat": "/chat/completions", "responses": "/responses"}
    return [
        (protocol, urllib.parse.urlunsplit((parts.scheme, parts.netloc, prefix + suffixes[protocol], "", "")))
        for protocol in protocols
    ]


def openai_chat_url() -> str:
    """Compatibility helper for callers needing the Chat endpoint."""
    return next((url for protocol, url in llm_endpoint_candidates() if protocol == "chat"), "")


def llm_request_payload(protocol: str, system_prompt: str, serialized_payload: str) -> dict[str, Any]:
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": serialized_payload},
    ]
    if protocol == "responses":
        return {
            "model": OPENAI_MODEL,
            "input": messages,
            "text": {"format": {"type": "json_object"}},
            "store": False,
            "stream": False,
        }
    return {
        "model": OPENAI_MODEL,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": messages,
        "stream": False,
    }


class LLMOutputError(ValueError):
    """Only use fixed, non-sensitive messages here; raw model output is private."""


def llm_response_text(protocol: str, response: Any) -> str:
    if not isinstance(response, dict) or response.get("error"):
        raise LLMOutputError("模型返回错误或无效响应")
    if protocol == "chat":
        choices = response.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise LLMOutputError("模型响应缺少 choices")
        choice = choices[0]
        if choice.get("finish_reason") not in (None, "stop"):
            raise LLMOutputError("模型输出未完成或被截断")
        message = choice.get("message")
        if not isinstance(message, dict):
            raise LLMOutputError("模型响应缺少 message")
        if message.get("refusal"):
            raise LLMOutputError("模型拒绝生成本次内容")
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            if any(isinstance(part, dict) and part.get("type") == "refusal" for part in content):
                raise LLMOutputError("模型拒绝生成本次内容")
            chunks = [part["text"] for part in content
                      if isinstance(part, dict) and isinstance(part.get("text"), str)]
            if "".join(chunks).strip():
                return "".join(chunks)
        raise LLMOutputError("模型响应没有可用文本")

    if response.get("status") not in (None, "completed") or response.get("incomplete_details"):
        raise LLMOutputError("模型输出未完成或被截断")
    chunks: list[str] = []
    output = response.get("output", [])
    if not isinstance(output, list):
        raise LLMOutputError("Responses 输出格式错误")
    for item in output:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue  # Reasoning and tool records are not final answer text.
        if item.get("role", "assistant") != "assistant":
            continue
        if item.get("status") not in (None, "completed"):
            raise LLMOutputError("模型输出未完成或被截断")
        content = item.get("content", [])
        if not isinstance(content, list):
            raise LLMOutputError("Responses 消息格式错误")
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "refusal":
                raise LLMOutputError("模型拒绝生成本次内容")
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                chunks.append(part["text"])
    if "".join(chunks).strip():
        return "".join(chunks)
    # Some compatible gateways return the SDK-style convenience field directly.
    if isinstance(response.get("output_text"), str) and response["output_text"].strip():
        return response["output_text"]
    raise LLMOutputError("Responses 响应没有可用文本")


def is_missing_llm_route(exc: urllib.error.HTTPError) -> bool:
    if exc.code == 405:
        return True
    if exc.code != 404:
        return False
    try:
        body = json.loads(exc.read(8192).decode("utf-8", errors="replace"))
        error = body.get("error", {}) if isinstance(body, dict) else {}
        codes = [body.get("code", "")] if isinstance(body, dict) else []
        if isinstance(error, dict):
            codes.extend([error.get("code", ""), error.get("type", "")])
        if any("model" in str(code).lower() for code in codes):
            return False  # A missing model is not a protocol/route mismatch.
    except (ValueError, TypeError, OSError):
        pass
    return True


def extract_json_payload(raw_text: str) -> dict[str, Any]:
    cleaned = normalize_whitespace(raw_text)
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    match = re.search(r"(\{.*\})", raw_text, flags=re.S)
    if not match:
        raise ValueError("LLM response missing JSON object")
    parsed = json.loads(match.group(1))
    if not isinstance(parsed, dict):
        raise ValueError("LLM response JSON is not an object")
    return parsed


def fetch_json(url: str, timeout: int = 12) -> Any:
    return json.loads(fetch_text(url, timeout=timeout))


def post_form_json(
    url: str,
    form_fields: list[tuple[str, str]],
    headers: dict[str, str] | None = None,
    timeout: int = 20,
) -> Any:
    headers = headers or {}
    encoded = urllib.parse.urlencode(form_fields).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=encoded,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded",
            **headers,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            return json.loads(response.read().decode(charset, errors="replace"))
    except urllib.error.URLError:
        cmd = [
            "curl",
            "-sS",
            "--compressed",
            "--connect-timeout",
            str(min(timeout, 4)),
            "--max-time",
            str(timeout),
            "-X",
            "POST",
        ]
        for header_key, header_value in headers.items():
            cmd.extend(["-H", f"{header_key}: {header_value}"])
        for key, value in form_fields:
            cmd.extend(["--data-urlencode", f"{key}={value}"])
        cmd.append(url)
        result = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            check=True,
        )
        return json.loads(result.stdout.decode("utf-8", errors="replace") or "{}")


def clean_html(raw: str) -> str:
    text = re.sub(r"<script\b[^>]*>.*?</script>", " ", raw, flags=re.I | re.S)
    text = re.sub(r"<style\b[^>]*>.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def keyword_matches(text: str, keyword: str) -> bool:
    normalized = normalize_whitespace(text).lower()
    normalized_keyword = normalize_whitespace(keyword).lower()
    if re.fullmatch(r"[a-z0-9\s/+-]+", normalized_keyword):
        pattern = r"\b" + re.escape(normalized_keyword).replace(r"\ ", r"\s+") + r"\b"
        return re.search(pattern, normalized) is not None
    return normalized_keyword in normalized


def parse_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    for parser in (
        lambda value: parsedate_to_datetime(value),
        lambda value: datetime.fromisoformat(value.replace("Z", "+00:00")),
    ):
        try:
            parsed = parser(raw)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=timezone.utc)
            return parsed
        except (TypeError, ValueError, IndexError):
            continue
    return None


def parse_feed_items(feed_text: str) -> list[dict[str, Any]]:
    root = ET.fromstring(feed_text)
    namespace = ""
    if root.tag.startswith("{"):
        namespace = root.tag.split("}", 1)[0] + "}"

    items: list[dict[str, Any]] = []
    channel = root.find(f"{namespace}channel")
    if channel is not None:
        xml_items = channel.findall(f"{namespace}item")
        for item in xml_items:
            title = item.findtext(f"{namespace}title") or ""
            link = item.findtext(f"{namespace}link") or ""
            description = item.findtext(f"{namespace}description") or ""
            encoded = ""
            for child in item:
                if child.tag.endswith("encoded") and child.text:
                    encoded = child.text
                    break
            pub_date = item.findtext(f"{namespace}pubDate")
            items.append(
                {
                    "title": normalize_whitespace(clean_html(title)),
                    "link": normalize_whitespace(link),
                    "summary": normalize_whitespace(clean_html(encoded or description)),
                    "published_at": parse_datetime(pub_date),
                }
            )
        return items

    for entry in root.findall(f".//{namespace}entry"):
        title = entry.findtext(f"{namespace}title") or ""
        link = ""
        for link_node in entry.findall(f"{namespace}link"):
            candidate = link_node.attrib.get("href", "")
            if candidate:
                link = candidate
                break
        summary = entry.findtext(f"{namespace}summary") or entry.findtext(
            f"{namespace}content"
        ) or ""
        published = entry.findtext(f"{namespace}published") or entry.findtext(
            f"{namespace}updated"
        )
        items.append(
            {
                "title": normalize_whitespace(clean_html(title)),
                "link": normalize_whitespace(link),
                "summary": normalize_whitespace(clean_html(summary)),
                "published_at": parse_datetime(published),
            }
        )
    return items


def first_sentence(text: str, max_len: int = 240) -> str:
    cleaned = normalize_whitespace(text)
    if not cleaned:
        return ""
    match = re.split(r"(?<=[\.\!\?。！？])\s+", cleaned, maxsplit=1)
    sentence = match[0]
    if len(sentence) <= max_len:
        return sentence
    return sentence[: max_len - 1].rstrip() + "…"


BOILERPLATE_RE = re.compile(
    r"(?i)\b(?:plus icon|click to expand|subscribe now|sign in|cookie policy|newsletter|advertisement)\b"
    r"|(?:\b(?:news|features|reviews|interviews|radar)\b\s*[\|/,]?\s*){3,}"
    r"|新闻\s*专题\s*评论\s*采访|雷达新闻|音乐新闻|点击展开"
)
MENU_RUN_RE = re.compile(
    r"(?i)(?:\b(?:news|features|reviews|interviews|videos|music|film|tv)\b[\s|/]+){4,}"
)


def scrub_boilerplate(text: str) -> str:
    cleaned = BOILERPLATE_RE.sub(" ", text or "")
    cleaned = MENU_RUN_RE.sub(" ", cleaned)
    return normalize_whitespace(cleaned)


def is_noisy_content(text: str) -> bool:
    lowered = normalize_whitespace(text).lower()
    if not lowered:
        return False
    if contains_any(lowered, CONTENT_NOISE_MARKERS):
        return True
    if lowered.count("menu") >= 2 or lowered.count("search") >= 2 or lowered.count("plus icon") >= 1:
        return True
    scrubbed = scrub_boilerplate(text)
    if text and len(scrubbed) < max(40, int(len(normalize_whitespace(text)) * 0.45)):
        return True
    return False


def strip_source_trail(text: str, source_name: str) -> str:
    """清除摘要末尾的信源名残留，如 '- Music Business Worldwide Music Business ...'"""
    if not source_name:
        return text
    # 匹配 " - SourceName" 或 " — SourceName" 及其后重复的信源名
    pattern = r"\s*[-—]\s*" + re.escape(source_name) + r"\s*(?:" + re.escape(source_name) + r"\s*)*(?:\S*\s*){0,5}$"
    cleaned = re.sub(pattern, "", text, flags=re.I).strip()
    # 如果没匹配到完整模式，尝试简单清除 " - SourceName" 尾部
    if cleaned == text and source_name in text:
        simple = re.sub(r"\s*[-—]\s*" + re.escape(source_name) + r".*$", "", text, flags=re.I).strip()
        if simple and len(simple) > len(text) * 0.3:
            cleaned = simple
    return cleaned if cleaned else text


TEASER_TAIL_RE = re.compile(
    r"(?i)\s*[-–—:]?\s*(?:check it out below|check it out|read more|here'?s why|see below|"
    r"watch below|click here|请在下面查看|点击查看|阅读更多)\.?\s*$"
)


CHROME_TEXT_RE = re.compile(
    r"(?i)(?:\bphoto by\b|\bgetty images\b|\billustration\b|\bread more\b|\bpreferred source\b|"
    r"\bminutes read\b|\bissued on\b|\blink gallery\b|\bfeatured image\b|\bview fullscreen\b|"
    r"\bclick to expand\b|\bimage credit\b|\bcourtesy of\b|\bpictured\b|\bcaption\b|"
    r"\bsubscribe\b|\bnewsletter\b|\badd .+ to your\b|\byou (?:might|may) also like\b|"
    r"\bis a (?:reporter|journalist|writer|editor)\b|"
    r"\bwhatsapp\b|\bfacebook\b|\btwitter\b|\bbluesky\b|\blinkedin\b|\bcopy link\b|"
    r"\bhours? ago\b|\bminutes? ago\b|\bvideo player\b|\bcover image\b|\bretry\b)"
)
CHROME_ZH_MARKERS = (
    "摄影", "图片来源", "盖蒂图片", "链接图库", "特色图片", "收藏夹", "分钟阅读", "查看全屏", "首选来源",
    "请参阅", "热门话题", "小时前", "分钟前", "请重试", "封面图片", "视频内容", "复制链接",
    "上分享", "展开社交", "WhatsApp", "在 Google 中添加",
)
HEAD_SECTION_CORE = (
    "album", "single", "song", "track", "ep", "mixtape", "tour", "chart", "label",
    "release", "debut", "concert", "billboard", "new music", "out now",
)


def strip_page_chrome(text: str) -> str:
    """Drop share bars, video-player labels, timestamps and bylines before translation."""
    cleaned = text or ""
    cleaned = re.split(
        r"(?i)\b(?:related stories|you might also like|share on|on social media|copy link)\b",
        cleaned,
    )[0]
    cleaned = re.sub(
        r"(?i)\b(?:on whatsapp|on facebook|on twitter|on bluesky|on linkedin|via whatsapp)\b",
        " ",
        cleaned,
    )
    cleaned = re.sub(r"(?i)\b\d+\s*(?:hours?|minutes?)\s+ago\b", " ", cleaned)
    cleaned = re.sub(r"(?i)(?:please retry|cover image|video content|video player|©[^.]{0,40})", " ", cleaned)
    cleaned = re.sub(r"(?:请参阅|热门话题|请重试封面图片|视频内容视频|复制链接|在 WhatsApp 上分享|在 Facebook 上分享|在 Twitter 上分享)", " ", cleaned)
    return normalize_whitespace(cleaned)


def is_article_chrome(text: str) -> bool:
    cleaned = normalize_whitespace(text)
    if not cleaned:
        return True
    if CHROME_TEXT_RE.search(cleaned):
        return True
    if any(marker in cleaned for marker in CHROME_ZH_MARKERS):
        return True
    return False


GENERIC_TITLE_WORDS = frozenset({
    "more", "moments", "uplifting", "makes", "make", "come", "true", "new", "best",
    "after", "over", "into", "with", "from", "this", "that", "week", "year", "live",
    "watch", "says", "said", "first", "latin", "music", "news", "billboard",
})


def article_subject_tokens(title: str) -> list[str]:
    return [token for token in content_tokens(title) if token not in GENERIC_TITLE_WORDS]


def extract_article_paragraphs(raw_html: str, title: str = "") -> list[str]:
    """Paragraphs from the article that matches the headline, skipping captions and chrome."""
    page = raw_html or ""
    page = re.sub(r"<(script|style|noscript|svg)\b[^>]*>.*?</\1>", " ", page, flags=re.I | re.S)
    page = re.sub(r"<(nav|header|footer|aside|form)\b[^>]*>.*?</\1>", " ", page, flags=re.I | re.S)
    articles = re.findall(r"<article\b[^>]*>(.*?)</article>", page, flags=re.I | re.S)
    mains = re.findall(r"<main\b[^>]*>(.*?)</main>", page, flags=re.I | re.S)
    candidates = articles or mains or [page]
    tokens = article_subject_tokens(title)

    def chunk_score(chunk: str) -> tuple[int, int]:
        text = clean_html(chunk).lower()
        overlap = sum(1 for token in tokens if token in text)
        return (overlap, len(text))

    chunk = max(candidates, key=chunk_score)
    if tokens and chunk_score(chunk)[0] == 0:
        return []
    paragraphs: list[str] = []
    scanned = 0
    for part in re.split(r"</p>|<br\s*/?>|</h[1-3]>|</li>", chunk, flags=re.I):
        scanned += 1
        if scanned > 40:
            break
        text = strip_page_chrome(scrub_boilerplate(normalize_whitespace(clean_html(part))))
        text = re.sub(r"(?i)^(?:share|explore|see also|read)\s+", "", text)
        text = re.sub(
            r"(?i)\b(?:music|news)\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}\s+by\s+[A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]+)?",
            " ",
            text,
        )
        text = re.split(r"(?i)\b(?:related stories|related|you might also like|share on|on social media)\b", text)[0].strip()
        if len(text) < 80 or is_noisy_content(text) or is_article_chrome(text):
            continue
        if tokens and not any(token in text.lower() for token in tokens):
            continue
        if text in paragraphs:
            continue
        paragraphs.append(text)
        if len(paragraphs) >= 3:
            break
    return paragraphs


def texts_too_similar(left: str, right: str, threshold: float = 0.62) -> bool:
    """True when two strings are the same fact, including a near-copy of a dek."""
    def norm(value: str) -> str:
        return re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", (value or "").lower())

    first, second = norm(left), norm(right)
    if len(first) < 12 or len(second) < 12:
        return False
    if first in second or second in first:
        return True

    def grams(value: str) -> set[str]:
        return {value[index:index + 2] for index in range(len(value) - 1)}

    left_grams, right_grams = grams(first), grams(second)
    if not left_grams or not right_grams:
        return False
    return len(left_grams & right_grams) / len(left_grams | right_grams) >= threshold


def body_fact_sentences(body: str, dek: str, title: str = "") -> list[str]:
    """Article sentences that are not the dek, ranked toward the headline."""
    prepared = scrub_boilerplate(body or "")
    prepared = re.sub(
        r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|Mr|Ms|Dr|St)\.",
        r"\1",
        prepared,
    )
    sentences = [
        part.strip()
        for part in re.split(r"(?<=[\.\!\?。！？])\s+", prepared)
        if part.strip()
    ]
    tokens = article_subject_tokens(title)
    kept: list[str] = []
    for sentence in sentences:
        sentence = TEASER_TAIL_RE.sub("", sentence).strip()
        if len(sentence) < 50 or is_noisy_content(sentence) or is_article_chrome(sentence):
            continue
        if dek and texts_too_similar(sentence, dek, threshold=0.55):
            continue
        if re.match(r"^[\d\)）\(（]", sentence):
            continue
        kept.append(sentence)
    def rank(sentence: str) -> int:
        lower = sentence.lower()
        return sum(1 for token in tokens if token in lower)

    matched = [sentence for sentence in kept if rank(sentence) > 0]
    if tokens and not matched:
        return []
    source = matched or kept
    newsy = [
        sentence for sentence in source
        if re.search(r"(?i)\b(?:now|will|announc\w*|open\w*|died|dead|host\w*|rul\w*|postpon\w*|cancel\w*)\b", sentence)
    ]
    pool = newsy or source
    pool.sort(key=rank, reverse=True)
    return pool[:3]


def body_lead_facts(body: str, dek: str, title: str = "") -> str:
    """One article sentence for fallback translation. Not the RSS dek."""
    sentences = body_fact_sentences(body, dek, title)
    return sentences[0][:420] if sentences else ""


def usable_lead(text: str) -> str:
    cleaned = scrub_boilerplate(text or "")
    if not cleaned or is_noisy_content(cleaned):
        return ""
    sentences = [part.strip() for part in re.split(r"(?<=[\.\!\?。！？])\s+", cleaned) if part.strip()]
    kept: list[str] = []
    for sentence in sentences:
        sentence = TEASER_TAIL_RE.sub("", sentence).strip()
        if len(sentence) < 40 or is_noisy_content(sentence):
            continue
        kept.append(sentence)
        if len(kept) >= 2:
            break
    lead = " ".join(kept)
    if len(lead) < 40:
        return ""
    return lead[:320]


def summary_source_text(item: NewsItem) -> str:
    """Facts from the article body. The RSS dek is not a summary."""
    return body_lead_facts(item.article_excerpt, item.summary, item.title)


def title_source_text(item: NewsItem) -> str:
    return item.title


def clean_title_for_summary(title: str) -> str:
    return normalize_whitespace(
        title.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    )


def title_based_cn_summary(item: NewsItem) -> str:
    title = clean_title_for_summary(item.title)
    patterns: list[tuple[re.Pattern[str], Any]] = [
        (
            re.compile(r"(?i)^(.+?) hit[s]? the ['\"]?(.+?)['\"]? in new song for ['\"]?(.+?)['\"]?$"),
            lambda m: f"{m.group(1)} 以新歌《{m.group(2)}》为《{m.group(3)}》带来联动曝光。",
        ),
        (
            re.compile(r"(?i)^(.+?) and (.+?) preview new song ['\"]?(.+?)['\"]? in (.+)$"),
            lambda m: f"{m.group(1)} 与 {m.group(2)} 预告合作新歌《{m.group(3)}》，并借 {m.group(4)} 释出预热片段。",
        ),
        (
            re.compile(r"(?i)^(.+?) announce(?:s)? new album ['\"]?(.+?)['\"]?$"),
            lambda m: f"{m.group(1)} 宣布推出新专辑《{m.group(2)}》。",
        ),
        (
            re.compile(r"(?i)^(.+?) announce(?:s)? (?:their |a )?new album (.+)$"),
            lambda m: f"{m.group(1)} 宣布新专辑《{m.group(2)}》的相关动态。",
        ),
        (
            re.compile(r"(?i)^(.+?) addresses? no-show at (.+)$"),
            lambda m: f"{m.group(1)} 回应在 {m.group(2)} 的缺席争议。",
        ),
        (
            re.compile(r"(?i)^(.+?) shot [& ]+hospitalized in (.+)$"),
            lambda m: f"{m.group(1)} 在 {m.group(2)} 发生中枪并住院事件。",
        ),
        (
            re.compile(r"(?i)^(.+?) .*cancel.* concert.*$"),
            lambda m: f"{m.group(1)} 取消了原定演出。",
        ),
        (
            re.compile(r"(?i)^(.+?) defends? (.+) booking.*$"),
            lambda m: f"{m.group(1)} 就 {m.group(2)} 的演出安排作出辩护。",
        ),
        (
            re.compile(r"(?i)^(.+?) sign(?:s|ed)? (.+)$"),
            lambda m: f"{m.group(1)} 公布新的签约或合作动态：{m.group(2)}。",
        ),
        (
            re.compile(r"(?i)^(.+?) extends? global partnership with (.+)$"),
            lambda m: f"{m.group(1)} 与 {m.group(2)} 延续全球合作关系。",
        ),
        (
            re.compile(r"(?i)^(.+?) exits? YouTube after (.+)$"),
            lambda m: f"{m.group(1)} 在 YouTube 任职 {m.group(2)} 后离开平台。",
        ),
        (
            re.compile(r"(?i)^A folk musician had her voice cloned by AI.*$"),
            lambda m: "一位民谣音乐人的声音被 AI 克隆，其录音作品还被版权方错误认领。",
        ),
        (
            re.compile(r"(?i)^Gemini is making it faster for (.+)$"),
            lambda m: f"Gemini 正让 {m.group(1)} 的触达速度变得更快。",
        ),
        (
            re.compile(r"(?i)^AI startup Rocket offers (.+)$"),
            lambda m: f"AI 初创公司 Rocket 推出 {m.group(1)} 的服务方案。",
        ),
        (
            re.compile(r"(?i)^(.+?) reveals? (.+ lineup.*)$"),
            lambda m: f"{m.group(1)} 公布了 {m.group(2)}。",
        ),
        (
            re.compile(r"(?i)^5 takeaways from (.+)$"),
            lambda m: f"这条新闻总结了 {m.group(1)} 的 5 个关键信息点。",
        ),
        (
            re.compile(r"(?i)^Trump suggests US could charge toll for (.+)$"),
            lambda m: f"特朗普表示，美国可能会就 {m.group(1)} 收取通行费用。",
        ),
        (
            re.compile(r"(?i)^As Trump's deadline approaches, Iranian leaders respond in defiance$"),
            lambda m: "随着特朗普设定的最后期限临近，伊朗方面以强硬姿态作出回应。",
        ),
        (
            re.compile(r"(?i)^Beer cans, helium balloons and mortgages: (.+)$"),
            lambda m: f"这条新闻梳理了战争对啤酒罐、氦气气球和房贷等领域带来的 {m.group(1)}。",
        ),
        (
            re.compile(r"(?i)^listen to (.+?) new song ['\"]?(.+?)['\"]?$"),
            lambda m: f"收听 {m.group(1)} 的新歌《{m.group(2)}》。",
        ),
        (
            re.compile(r"(?i)^(.+?) get[s]? .+ on new song ['\"]?(.+?)['\"]?$"),
            lambda m: f"{m.group(1)} 发布新歌《{m.group(2)}》。",
        ),
        (
            re.compile(r"(?i)^new music releases and upcoming albums in (\d{4})$"),
            lambda m: f"{m.group(1)} 年最新音乐发行与即将推出的专辑汇总。",
        ),
    ]

    for pattern, formatter in patterns:
        match = pattern.match(title)
        if match:
            return formatter(match)

    return trim_title(title, 90)


def heuristic_cn_summary(item: NewsItem) -> str:
    return title_based_cn_summary(item)


def translate_via_deepl(text: str, timeout: int = 20) -> str:
    if not DEEPL_API_KEY:
        raise RuntimeError("DEEPL_API_KEY is not configured")
    payload = post_form_json(
        DEEPL_API_URL,
        form_fields=[
            ("text", text),
            ("target_lang", "ZH"),
            ("preserve_formatting", "1"),
        ],
        headers={"Authorization": f"DeepL-Auth-Key {DEEPL_API_KEY}"},
        timeout=timeout,
    )
    translations = payload.get("translations", [])
    if not translations:
        raise ValueError("DeepL response missing translations")
    translated = normalize_whitespace(translations[0].get("text", ""))
    if not translated:
        raise ValueError("DeepL returned empty translation")
    return translated


TRANSLATION_GLOSSARY = (
    (re.compile(r"(?i)\b(?:takes?|taking)\s+(?:a\s+|another\s+)?dig\s+at\b"), "mocks"),
    (re.compile(r"(?i)\bgoes wild\b"), "throws a tantrum"),
    (re.compile(r"(?i)\bsnark\b"), "mockery"),
    (re.compile(r"(?i)\bai slop\b"), "low-quality AI content"),
    (re.compile(r"(?i)\bslop\b"), "low-quality content"),
    (re.compile(r"(?i)\bappointment drops\b"), "scheduled releases"),
    (re.compile(r"(?i)\bHeated Rivalry\b"), "XQHEATEDRIVALRYQ"),
    (re.compile(r"(?i)\bBleach\b"), "XQBLEACHQ"),
    (re.compile(r"(?i)\bThe Body\b"), "XQTHEBODYQ"),
    (re.compile(r"Cañada Real Galiana"), "XQCANADAREALQ"),
    (re.compile(r"(?i)\bbop\b"), "pop song"),
    (re.compile(r"(?i)\baughts\b"), "2000s"),
    (re.compile(r"(?i)\banthem\b"), "hit song"),
    (re.compile(r"(?i)\broutine\b"), "dance number"),
)
NAME_FUNCTION_WORDS = frozenset(
    "the a an of and in on for to at with from by as its their his her he she it they we you "
    "how why what when where who watch check says said say new after before into over about "
    "there these those will can may might not but or if than then just also most some any all "
    "one two first second live war president users biggest request researchers internet was "
    "because still were heat filming song changed confirms confirm cast makes make debut scores "
    "score reflects announces announce wants want feels feel play playing bring shares shared "
    "is are has have had would could should only so very more off out up down be been this that "
    "his her".split()
)


def apply_translation_glossary(text: str) -> str:
    for pattern, replacement in TRANSLATION_GLOSSARY:
        text = pattern.sub(replacement, text)
    return text


def mask_proper_names(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Keep people, works, and stylized names in their original spelling."""
    token_re = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’$&.-]*")
    matches = list(token_re.finditer(text))
    spans: list[tuple[int, int]] = []
    index = 0
    while index < len(matches):
        word = matches[index].group()
        if not _is_name_token(word):
            index += 1
            continue
        end = index
        while end + 1 < len(matches):
            gap = text[matches[end].end():matches[end + 1].start()]
            if gap != " " or not _is_name_token(matches[end + 1].group()):
                break
            end += 1
        words = [matches[pos].group() for pos in range(index, end + 1)]
        # "The Body" / "The Weeknd": a function word plus a name.
        if index > 0 and text[matches[index - 1].end():matches[index].start()] == " ":
            previous = matches[index - 1].group()
            if previous.lower() in {"the", "a"} and words:
                words = [previous, *words]
                start = matches[index - 1].start()
            else:
                start = matches[index].start()
        else:
            start = matches[index].start()
        keep = 2 <= len(words) <= 3 or (len(words) == 1 and _is_stylized_token(words[0]))
        if keep:
            spans.append((start, matches[end].end()))
        index = end + 1
    pairs: list[tuple[str, str]] = []
    masked = text
    for number, (start, end) in enumerate(reversed(spans)):
        original = text[start:end].strip(".,;:")
        pairs.append((original, original))
        masked = masked[:start] + f"「{original}」" + masked[end:]
    pairs.reverse()
    return masked, pairs


def _is_name_token(word: str) -> bool:
    if not re.fullmatch(r"[A-Z][A-Za-z0-9'’$&.-]*", word) and not _is_stylized_token(word):
        return False
    if word.lower() in NAME_FUNCTION_WORDS and not _is_stylized_token(word):
        return False
    return True


def _is_stylized_token(word: str) -> bool:
    core = word.strip(".")
    if not re.search(r"[A-Za-z]", core):
        return False
    if re.fullmatch(r"[A-Z]{3,}\d*", core):
        return True
    if "$" in word:
        return True
    if any(char.isdigit() for char in word) and not re.search(r"\d{4}", core) and not re.fullmatch(r"\d+-[A-Za-z]+", core):
        return True
    return word.count(".") >= 2


def prepare_translation_text(text: str) -> str:
    """Light wording fixes only. Do not wrap names in quotes."""
    return apply_translation_glossary(text)


def restore_proper_names(text: str, pairs: list[tuple[str, str]]) -> str:
    for key, original in pairs:
        text = text.replace(key, original)
    return normalize_whitespace(text)


def translate_via_google_unofficial(text: str, timeout: int = 12) -> str:
    text = truncate_text(text, 450).replace("…", "")
    url = (
        "https://translate.googleapis.com/translate_a/single"
        f"?client=gtx&sl=auto&tl=zh-CN&dt=t&q={urllib.parse.quote(text)}"
    )
    payload = fetch_json(url, timeout=timeout)
    translated = "".join(
        part[0] for part in payload[0] if isinstance(part, list) and part and part[0]
    )
    translated = normalize_whitespace(translated)
    if not translated:
        raise ValueError("Google unofficial translate returned empty translation")
    return translated


def translate_via_mymemory(text: str, timeout: int = 12) -> str:
    query = truncate_text(text, 450).replace("…", "")
    url = "https://api.mymemory.translated.net/get?" + urllib.parse.urlencode(
        {"q": query, "langpair": "en|zh-CN"}
    )
    payload = fetch_json(url, timeout=timeout)
    if not isinstance(payload, dict):
        raise ValueError("MyMemory returned empty translation")
    data = payload.get("responseData")
    if not isinstance(data, dict):
        raise ValueError("MyMemory returned empty translation")
    translated = normalize_whitespace(str(data.get("translatedText") or ""))
    if not translated or "MYMEMORY WARNING" in translated.upper():
        raise ValueError("MyMemory returned empty translation")
    return translated


FLOWERY_PHRASES = ("值得关注", "引发热议", "可借势", "引发广泛", "不容错过", "刷屏")
QUOTE_CHARS = "「」“”‘’『』\"'"


def polish_chinese_text(text: str, *, headline: bool = False) -> str:
    """Strip decorative quotes and ellipses. Keep 《》 around works."""
    cleaned = text or ""
    cleaned = cleaned.replace("「", "").replace("」", "")
    cleaned = cleaned.replace("“", "").replace("”", "")
    cleaned = cleaned.replace("‘", "").replace("’", "")
    cleaned = cleaned.replace("『", "").replace("』", "")
    cleaned = cleaned.replace("…", "").replace("...", "")
    cleaned = re.sub(r"(?i)(阅读更多|read more)[:：].*$", "", cleaned)
    cleaned = cleaned.replace("XQHEATEDRIVALRYQ", "Heated Rivalry")
    cleaned = cleaned.replace("XQBLEACHQ", "Bleach")
    cleaned = cleaned.replace("《漂白》", "《Bleach》")
    cleaned = cleaned.replace("XQTHEBODYQ", "The Body")
    cleaned = cleaned.replace("XQCANADAREALQ", "Cañada Real Galiana")
    cleaned = re.sub(r"XQ[A-Z0-9]{4,}Q", "", cleaned)
    cleaned = re.sub(r"\s*([，。！？；：、])\s*", r"\1", cleaned)
    cleaned = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", cleaned)
    cleaned = re.sub(r"(?<=[\u4e00-\u9fff])(?=[A-Z])", " ", cleaned)
    cleaned = re.sub(r"(?<=[A-Za-z])(?=[\u4e00-\u9fff])", " ", cleaned)
    cleaned = re.sub(r"[，、]{2,}", "，", cleaned)
    cleaned = cleaned.strip(" \t，、；：")
    if headline:
        cleaned = cleaned.rstrip("。！？")
    elif cleaned and has_cjk(cleaned) and cleaned[-1] not in "。！？》":
        cleaned += "。"
    return normalize_whitespace(cleaned)


def cjk_len(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text or ""))


def fit_key_line(text: str) -> str:
    """One factual line, about 20–80 Chinese characters, without a trailing period."""
    cleaned = polish_chinese_text(text or "", headline=True).strip("。！？")
    if cjk_len(cleaned) < KEY_LINE_MIN_CJK:
        return ""
    if cjk_len(cleaned) <= KEY_LINE_MAX_CJK:
        return cleaned
    clauses = [part.strip() for part in re.split(r"[，；、。]", cleaned) if part.strip()]
    acc = ""
    for clause in clauses:
        trial = f"{acc}，{clause}" if acc else clause
        if cjk_len(trial) > KEY_LINE_MAX_CJK:
            break
        acc = trial
    acc = acc.strip("，；、 ")
    if KEY_LINE_MIN_CJK <= cjk_len(acc) <= KEY_LINE_MAX_CJK:
        return acc
    return ""


def key_line_problems(text: str, dek: str = "") -> str:
    problem = chinese_text_problems(text, min_cjk=KEY_LINE_MIN_CJK)
    if problem:
        return problem
    if cjk_len(text) > KEY_LINE_MAX_CJK:
        return "超过一句的长度"
    if dek and texts_too_similar(text, dek):
        return "与导语过于接近"
    if is_article_chrome(text):
        return "正文杂质"
    if re.match(r"^[0-9]+[)）]", text) or re.match(r"^[（(]", text):
        return "句子残缺"
    if any(marker in text for marker in ("相关故事", "查看这篇文章", "查看此帖子", "你可能也喜欢", "感谢上帝", "序言", " by ", "出色的读者")):
        return "句子残缺"
    if re.search(r"由\s*[A-Za-z]{2,}\s*于", text):
        return "句子残缺"
    if re.match(r"^(?:他的|她的|他们的|然而|作为|公告中|请参阅|热门话题|出版商称)", text):
        return "句子残缺"
    return ""


def chinese_text_problems(text: str, *, min_cjk: int = 8) -> str:
    if not text or not text.strip():
        return "空文本"
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = re.findall(r"[A-Za-z]{4,}", text)
    if cjk < min_cjk:
        return "中文过少"
    # Names and titles stay in English. Only reject when Chinese is scarce.
    if cjk < 20 and len("".join(latin)) > cjk * 2:
        return "大段英文未译"
    if any(mark in text for mark in ("「", "」", "…")):
        return "残留引号或省略号"
    if text.count("“") + text.count("”") > 2:
        return "引号过多"
    if any(phrase in text for phrase in FLOWERY_PHRASES):
        return "空话"
    lowered = text.lower()
    if any(marker in lowered for marker in ("mymemory warning", "query length", "too many requests", "请求太多")):
        return "翻译接口错误"
    return ""


def translation_is_usable(translated: str, original: str, *, min_cjk: int = 8) -> bool:
    if not translated or translated == original:
        return False
    return chinese_text_problems(translated, min_cjk=min_cjk) == ""


def translate_without_deepl(text: str, timeout: int = 12, *, headline: bool = False) -> str:
    """Google first; MyMemory only when Google is empty, unusable, or unreachable."""
    prepared = prepare_translation_text(text)
    min_cjk = 6 if headline else 15
    errors: list[Exception] = []
    for translator in (translate_via_google_unofficial, translate_via_mymemory):
        try:
            translated = polish_chinese_text(translator(prepared, timeout=timeout), headline=headline)
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
            TimeoutError,
            json.JSONDecodeError,
            RuntimeError,
            ValueError,
            TypeError,
            IndexError,
        ) as exc:
            errors.append(exc)
            continue
        if translation_is_usable(translated, text, min_cjk=min_cjk):
            return translated
        errors.append(ValueError("Translation did not return Chinese"))
    if errors:
        raise errors[-1]
    raise ValueError("Translation did not return Chinese")


def translate_verified(
    text: str,
    state: dict[str, Any],
    cache_namespace: str,
) -> TranslationResult:
    text = normalize_whitespace(text)
    if not text:
        return TranslationResult("", False, "原文为空")
    # Old entries can be untranslated originals saved after an API failure.
    # Version the keys, and only cache successful Chinese translations.
    cache = state.setdefault("translation_cache", {})
    cache_key = hashlib.sha256(f"verified-v10|{cache_namespace}|{text}".encode("utf-8")).hexdigest()
    with TRANSLATION_CACHE_LOCK:
        cached = cache.get(cache_key)
    if isinstance(cached, str) and cached != text and has_cjk(cached):
        return TranslationResult(cached, True)
    if not REMOTE_TRANSLATION_ENABLED:
        return TranslationResult(text, False, "远程翻译未启用")
    try:
        headline = cache_namespace == "title" or cache_namespace.endswith(":title")
        if DEEPL_API_KEY:
            translated = polish_chinese_text(
                translate_via_deepl(prepare_translation_text(text), timeout=20),
                headline=headline,
            )
        else:
            translated = translate_without_deepl(text, timeout=12, headline=headline)
        if not translation_is_usable(translated, text, min_cjk=6 if headline else 15):
            raise ValueError("Translation did not return Chinese")
    except (
        urllib.error.URLError,
        http.client.HTTPException,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
        TimeoutError,
        json.JSONDecodeError,
        RuntimeError,
        ValueError,
        TypeError,
        IndexError,
    ) as exc:
        return TranslationResult(text, False, error_reason(exc))
    with TRANSLATION_CACHE_LOCK:
        cache[cache_key] = translated
    return TranslationResult(translated, True)


def translate_text_to_zh(
    text: str,
    state: dict[str, Any],
    diagnostics: list[str],
    cache_namespace: str = "default",
    record_errors: bool = False,
) -> str:
    result = translate_verified(text, state, cache_namespace)
    if not result.verified and record_errors:
        diagnostics.append(f"翻译失败：{result.error}")
    return result.text


def enrich_cn_summaries(
    sections: dict[str, list[NewsItem]],
    state: dict[str, Any],
    diagnostics: list[str],
) -> None:
    items = [item for section_items in sections.values() for item in section_items]

    def translate_item(item: NewsItem) -> tuple[NewsItem, str, str]:
        sentences = body_fact_sentences(item.article_excerpt, item.summary, item.title)
        if not sentences:
            return item, "", "缺少可用正文"
        last_error = "无法整理成一句要点"
        for index, sentence in enumerate(sentences):
            result = translate_verified(sentence, state, f"{item.section}:summary:{index}")
            line = fit_key_line(result.text) if result.verified else ""
            problem = key_line_problems(line) if line else (result.error or last_error)
            if result.verified and not problem:
                return item, line, ""
            last_error = problem
        return item, "", last_error

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(translate_item, item): item for item in items}
        for future in concurrent.futures.as_completed(futures):
            item = futures[future]
            try:
                _, line, problem = future.result()
                item.translation_verified = bool(line) and not problem
                item.translation_error = problem
                item.cn_summary = line if item.translation_verified else ""
                item.cn_title = item.cn_summary
            except Exception as exc:
                item.translation_verified = False
                item.translation_error = error_reason(exc)
            if not item.translation_verified:
                diagnostics.append(f"基础翻译失败（{item.source_name}）：{item.translation_error}")


def fetch_article_excerpt(
    url: str, state: dict[str, Any], diagnostics: list[str], title: str = "",
) -> str:
    cache = state.setdefault("article_cache", {})
    cache_key = hashlib.sha256(f"body-v10|{title}|{url}".encode("utf-8")).hexdigest()
    with TRANSLATION_CACHE_LOCK:
        if cache_key in cache:
            return cache[cache_key]

    try:
        raw_html = fetch_text(url, timeout=12)
        paragraphs = extract_article_paragraphs(raw_html, title)
        excerpt = truncate_text("\n".join(paragraphs), 1800)
    except (
        urllib.error.URLError,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
        TimeoutError,
    ) as exc:
        diagnostics.append(f"正文抓取失败: {url} ({exc})")
        excerpt = ""

    with TRANSLATION_CACHE_LOCK:
        cache[cache_key] = excerpt
    return excerpt


def enrich_article_excerpts(
    sections: dict[str, list[NewsItem]],
    state: dict[str, Any],
    diagnostics: list[str],
) -> None:
    items: list[NewsItem] = []
    for section_items in sections.values():
        items.extend(section_items)

    def load_excerpt(item: NewsItem) -> tuple[NewsItem, str]:
        if not item.link:
            return item, ""
        return item, fetch_article_excerpt(item.link, state, diagnostics, item.title)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(load_excerpt, item) for item in items]
        for future in concurrent.futures.as_completed(futures):
            item, excerpt = future.result()
            item.article_excerpt = excerpt


def call_llm_json(
    system_prompt: str,
    user_payload: dict[str, Any],
    state: dict[str, Any],
    diagnostics: list[str],
    cache_namespace: str,
    health: ReportHealth,
    *,
    cache_validator: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any] | None:
    if not llm_is_configured():
        llm_failed(health, diagnostics, cache_namespace, "模型配置不完整，请检查 OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL")
        return None

    try:
        endpoints = llm_endpoint_candidates()
        serialized_payload = json.dumps(user_payload, ensure_ascii=False, sort_keys=True)
        cache = state.setdefault("llm_cache", {})
        cache_basis = {
            "version": "dual-api-v1",
            "endpoints": endpoints,
            "namespace": cache_namespace,
            "model": OPENAI_MODEL,
            "system_prompt": system_prompt,
            "payload": user_payload,
        }
        cache_key = hashlib.sha256(
            json.dumps(cache_basis, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        with TRANSLATION_CACHE_LOCK:
            cached = cache.get(cache_key)
        if isinstance(cached, dict):
            if cache_validator is None or cache_validator(cached):
                health.llm_protocols[cache_namespace] = "cache"
                return cached
            with TRANSLATION_CACHE_LOCK:
                cache.pop(cache_key, None)
            diagnostics.append(f"LLM {cache_namespace}：忽略未通过内容校验的缓存")

        for index, (protocol, url) in enumerate(endpoints):
            response = None
            for attempt in range(3):
                try:
                    response = post_json(
                        url,
                        llm_request_payload(protocol, system_prompt, serialized_payload),
                        timeout=OPENAI_TIMEOUT,
                        headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
                    )
                    break
                except urllib.error.HTTPError as exc:
                    if exc.code in {500, 502, 503, 504} and attempt < 2:
                        diagnostics.append(
                            f"LLM {cache_namespace}：HTTP {exc.code}，{attempt + 1} 秒后重试同一接口"
                        )
                        time.sleep(0.25 * (attempt + 1))
                        continue
                    if index == 0 and len(endpoints) > 1 and is_missing_llm_route(exc):
                        diagnostics.append(
                            f"LLM {cache_namespace}：{protocol} 端点不可用（HTTP {exc.code}），尝试另一接口"
                        )
                        exc.close()
                        response = None
                        break
                    raise
                except (TimeoutError, subprocess.TimeoutExpired):
                    if attempt < 2:
                        diagnostics.append(f"LLM {cache_namespace}：超时，{attempt + 1} 秒后重试同一接口")
                        time.sleep(0.25 * (attempt + 1))
                        continue
                    raise
            if response is None:
                continue
            parsed = extract_json_payload(llm_response_text(protocol, response))
            if cache_validator is None or cache_validator(parsed):
                with TRANSLATION_CACHE_LOCK:
                    cache[cache_key] = parsed
            health.llm_protocols[cache_namespace] = protocol
            diagnostics.append(f"LLM {cache_namespace}：{protocol} 调用成功")
            return parsed
        raise LLMOutputError("模型接口不可用")
    except (
        urllib.error.URLError,
        http.client.HTTPException,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
        TimeoutError,
        json.JSONDecodeError,
        ValueError,
        TypeError,
        KeyError,
    ) as exc:
        llm_failed(health, diagnostics, cache_namespace, error_reason(exc))
        return None


def validated_enrichment(
    result: dict[str, Any],
    expected_ids: set[str],
    dek_by_id: dict[str, str] | None = None,
) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """Validate each requested ID independently, so only failed items need repair."""
    dek_by_id = dek_by_id or {}
    valid: dict[str, tuple[str, str]] = {}
    issues = {item_id: "缺少返回条目" for item_id in expected_ids}
    result_items = result.get("items")
    if not isinstance(result_items, list):
        return valid, {item_id: "返回 items 格式错误" for item_id in expected_ids}
    seen: set[str] = set()
    for entry in result_items:
        if not isinstance(entry, dict):
            continue
        item_id = entry.get("id")
        if not isinstance(item_id, str) or item_id not in expected_ids:
            continue
        if item_id in seen:
            valid.pop(item_id, None)
            issues[item_id] = "重复返回 ID"
            continue
        seen.add(item_id)
        title, summary = entry.get("cn_title"), entry.get("summary_zh")
        if not isinstance(summary, str) or not has_cjk(summary):
            issues[item_id] = "缺少有效中文摘要"
            continue
        if not isinstance(title, str):
            title = ""
        title = polish_chinese_text(title, headline=True) if isinstance(title, str) else ""
        summary = fit_key_line(summary)
        summary_problem = key_line_problems(summary, dek_by_id.get(item_id, ""))
        if not has_cjk(title):
            title = summary
        if summary_problem:
            issues[item_id] = "摘要不合格：" + summary_problem
            continue
        valid[item_id] = (title, summary)
        issues.pop(item_id, None)
    return valid, issues


ITEM_ENRICHMENT_PROMPT = (
    "你是中文新闻编辑。只根据 article_body 改写，不补充正文里没有的事实。"
    "rss_description 是导语或副标题，禁止复述，也禁止近义改写。输出简体中文 JSON。"
    "必须为每个输入 ID 返回且仅返回一条，保留原始 ID，不得遗漏、重复或改号。"
    "cn_title 写成「主体｜一句短标题」，主体是人名、厂牌或平台，短标题不堆数字。"
    "summary_zh 是另外1到2句，必须写出标题里没有的事实：人物、作品、日期、数字、地点。"
    "摘要不能复述标题。20到80个汉字可以略超出，但不要写第三句。"
    "不要标题党，不要省略号，不要抒情，不要故事腔，不要比喻，不要写「值得关注」「引发热议」「可借势」。"
    "不要用引号包住人名、地名、机构名或缩写。作品名（歌曲、专辑、电影、剧集）才用《》。只有真正的引语才保留引号。"
    "常见公众人物用通用中文译名；不常见的人名、厂牌和品牌保留英文原文，两边不要加引号。"
    "正文不够写出这句要点时，summary_zh 留空。"
)


def enrich_items_with_llm(
    sections: dict[str, list[NewsItem]],
    state: dict[str, Any],
    diagnostics: list[str],
    health: ReportHealth,
) -> None:
    items: list[NewsItem] = []
    for section_items in sections.values():
        items.extend(section_items)
    if not items:
        return

    if not llm_is_configured():
        llm_failed(health, diagnostics, "item_enrichment", "模型配置不完整，请检查 OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL")
        return

    payload_items: list[dict[str, Any]] = []
    skipped = [item for item in items if not (item.article_excerpt or "").strip()]
    items = [item for item in items if (item.article_excerpt or "").strip()]
    for item in skipped:
        diagnostics.append(f"LLM item_enrichment：{item.source_name} 没有可用正文，已跳过")
    if not items:
        llm_failed(health, diagnostics, "item_enrichment", "没有可加工的正文")
        return
    for index, item in enumerate(items, start=1):
        payload_items.append(
            {
                "id": f"item_{index}",
                "section": SECTION_TITLES.get(item.section, item.section),
                "tag": item.tag,
                "source": item.source_name,
                "title": item.title,
                "rss_description": item.summary,
                "article_body": truncate_text(item.article_excerpt, 1500),
                "published_at": item.published_at.isoformat() if item.published_at else "",
                "link": item.link,
            }
        )

    system_prompt = ITEM_ENRICHMENT_PROMPT
    payload = {
        "goal": "生成下午播报所需的中文情报条目",
        "items": payload_items,
        "output_schema": {
            "items": [
                {
                    "id": "item_1",
                    "cn_title": "短标签",
                    "summary_zh": "20到80个汉字的一句要点",
                }
            ]
        },
    }
    by_id = {payload_item["id"]: item for payload_item, item in zip(payload_items, items)}
    dek_by_id = {entry["id"]: entry.get("rss_description") or "" for entry in payload_items}
    completed: dict[str, tuple[str, str]] = {}
    # A successful API response can still omit items. Repair only those items once;
    # Failed repair requests cannot invalidate the already validated AI results.
    for attempt in range(2):
        requested_ids = {entry["id"] for entry in payload["items"]}
        result = call_llm_json(
            system_prompt, payload, state, diagnostics, "item_enrichment", health,
            cache_validator=lambda value, ids=requested_ids: not validated_enrichment(value, ids, dek_by_id)[1],
        )
        if result is None:
            if not completed:
                return
            reason = health.llm_failures.pop("item_enrichment")
            break
        valid, issues = validated_enrichment(result, requested_ids, dek_by_id)
        completed.update(valid)
        pending = [entry for entry in payload_items if entry["id"] not in completed]
        if not pending:
            break
        detail = "；".join(f"{entry['id']}: {issues[entry['id']]}" for entry in pending)
        if attempt == 0:
            diagnostics.append(
                f"LLM item_enrichment：已通过 {len(completed)}/{len(by_id)} 条，仅补全 {len(pending)} 条（{detail}）"
            )
            payload = {**payload, "items": pending, "repair_issues": issues}
        else:
            reason = f"新闻加工补全后仍不完整（{detail}）"
            if not completed:
                llm_failed(health, diagnostics, "item_enrichment", reason)
                return

    for item_id, (title, summary) in completed.items():
        by_id[item_id].cn_title = title
        by_id[item_id].cn_summary = summary
    if len(completed) < len(by_id):
        restored = 0
        for item_id, item in by_id.items():
            if item_id in completed:
                continue
            if key_line_problems(item.cn_summary):
                item.cn_summary = ""
                item.translation_verified = False
                continue
            restored += 1
        dropped_ids = [item_id for item_id, item in by_id.items() if item_id not in completed and not item.cn_summary]
        warning = (
            f"保留 {len(completed)}/{len(by_id)} 条模型摘要，"
            f"另有 {restored} 条改用正文翻译"
            + (f"，仍无摘要 {','.join(dropped_ids)}" if dropped_ids else "")
            + f"；{reason}"
        )
        health.llm_warnings["item_enrichment"] = warning
        diagnostics.append(f"LLM item_enrichment：{warning}")
    else:
        diagnostics.append(f"LLM item_enrichment：内容校验通过 {len(completed)}/{len(by_id)} 条")


def empty_report_sections() -> dict[str, list[NewsItem]]:
    return {section: [] for section in SECTION_TITLES if section not in {"holiday_events", "ops_suggestions"}}


def fold_music_news(sections: dict[str, list[NewsItem]]) -> None:
    extra = list(sections.get("music_news") or [])
    if not extra:
        return
    kept = [
        item for item in extra
        if not contains_any(
            f"{item.title} {item.summary}",
            ("burglary", "burglar", "burglars", "shot", "shooting", "hospitalized", "arrested",
             "lawsuit", "divorce", "playlist", "vampire", "selects"),
        )
    ]
    sections.setdefault("head_releases", []).extend(kept)
    sections["music_news"] = []


def item_score_key(item: NewsItem) -> tuple[float, float]:
    return (item.score, item.published_at.timestamp() if item.published_at else 0)


NAME_STOPWORDS = {
    "music", "news", "album", "song", "track", "video", "watch", "live", "debut",
    "show", "says", "with", "from", "after", "about", "their", "this", "that",
    "today", "week", "year", "first", "best", "review", "reviews", "feature",
    "interview", "world", "president", "minister",
}


def content_tokens(text: str) -> set[str]:
    """Proper names and stylized tokens, so generic headlines do not collapse together."""
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9$]{3,}", text or "")
    names = {
        token.lower()
        for token in tokens
        if any(char.isupper() for char in token) and token.lower() not in NAME_STOPWORDS
    }
    names.update(re.findall(r"\b(?:g20|g7|nato)\b", (text or "").lower()))
    return names


def same_story(left: NewsItem, right: NewsItem) -> bool:
    if story_keys(left) & story_keys(right):
        return True
    left_tokens = content_tokens(left.title)
    right_tokens = content_tokens(right.title)
    shared = left_tokens & right_tokens
    if len(shared) >= 2:
        return True
    if len(left_tokens) < 2 or len(right_tokens) < 2:
        return False
    return len(shared) / min(len(left_tokens), len(right_tokens)) >= 0.6


def story_keys(item: NewsItem) -> set[str]:
    keys: set[str] = set()
    link = normalize_whitespace(item.link).split("?")[0].rstrip("/").lower()
    if link:
        keys.add("link:" + link)
    title = normalize_title_key(item.title)
    if title:
        keys.add("title:" + title)
    cn_title = normalize_title_key(item.cn_title)
    if cn_title:
        keys.add("title:" + cn_title)
    return keys


def covered_story_index(state: dict[str, Any], report_date: date) -> set[str]:
    cutoff = report_date - timedelta(days=COVERED_STORY_DAYS)
    keys: set[str] = set()
    kept: list[dict[str, Any]] = []
    for entry in state.get("covered_stories") or []:
        if not isinstance(entry, dict):
            continue
        try:
            entry_date = date.fromisoformat(str(entry.get("date", "")))
        except ValueError:
            continue
        if entry_date < cutoff:
            continue
        kept.append(entry)
        if entry_date > report_date:
            continue
        for key in entry.get("keys") or []:
            if isinstance(key, str) and key:
                keys.add(key)
    state["covered_stories"] = kept
    return keys


def remember_covered_stories(
    state: dict[str, Any], sections: dict[str, list[NewsItem]], report_date: date,
) -> None:
    entries = state.setdefault("covered_stories", [])
    for section, items in sections.items():
        if section in {"holiday_events", "ops_suggestions", "music_news"}:
            continue
        for item in items:
            entries.append(
                {
                    "date": report_date.isoformat(),
                    "keys": sorted(story_keys(item)),
                    "title": trim_title(item.title, 120),
                }
            )
    covered_story_index(state, report_date)


def dedupe_sections(
    sections: dict[str, list[NewsItem]], state: dict[str, Any], report_date: date,
) -> list[str]:
    """Drop stories already sent, and the same story appearing in two sections."""
    fold_music_news(sections)
    covered = covered_story_index(state, report_date)
    accepted: list[NewsItem] = []
    notes: list[str] = []
    for section, items in list(sections.items()):
        kept: list[NewsItem] = []
        for item in items:
            keys = story_keys(item)
            if keys & covered or any(same_story(item, previous) for previous in accepted):
                reason = "近两周已报道" if keys & covered else "同日重复"
                notes.append(f"跳过{reason}：{trim_title(item.title, 80)}")
                continue
            accepted.append(item)
            kept.append(item)
        sections[section] = kept
    return notes


def cap_items_per_source(items: list[NewsItem], per_source: int = 2) -> list[NewsItem]:
    if len({item.source_name for item in items}) <= 1:
        return list(items)
    counts: dict[str, int] = {}
    kept: list[NewsItem] = []
    for item in items:
        if counts.get(item.source_name, 0) >= per_source:
            continue
        counts[item.source_name] = counts.get(item.source_name, 0) + 1
        kept.append(item)
    return kept


def balance_politics(items: list[NewsItem]) -> list[NewsItem]:
    limit = SECTION_LIMITS.get("politics", 6)
    ordered = sorted(items, key=item_score_key, reverse=True)
    non_us = [item for item in ordered if item.source_key not in US_POLITICS_SOURCES]
    us = [item for item in ordered if item.source_key in US_POLITICS_SOURCES]
    ordered = cap_items_per_source(ordered, 2)
    if not non_us or not us:
        return ordered[:limit]
    non_us = [item for item in ordered if item.source_key not in US_POLITICS_SOURCES]
    us = [item for item in ordered if item.source_key in US_POLITICS_SOURCES]
    picked = non_us[: max(limit - 2, 0)] + us[:2]
    picked.sort(key=item_score_key, reverse=True)
    return picked[:limit]


def mix_outlets(items: list[NewsItem], limit: int = 5, per_source: int = 3) -> list[NewsItem]:
    """Fill a section from more than one outlet when the pool has them."""
    if len({item.source_name for item in items}) <= 1:
        return items[:limit]
    buckets: dict[str, list[NewsItem]] = {}
    order: list[str] = []
    for item in items:
        buckets.setdefault(item.source_name, []).append(item)
        if item.source_name not in order:
            order.append(item.source_name)
    picked: list[NewsItem] = []
    while len(picked) < limit:
        progressed = False
        for name in order:
            bucket = buckets[name]
            if not bucket:
                continue
            if sum(1 for chosen in picked if chosen.source_name == name) >= per_source:
                continue
            picked.append(bucket.pop(0))
            progressed = True
            if len(picked) >= limit:
                break
        if not progressed:
            break
    return picked


def take_diverse(section: str, items: list[NewsItem]) -> list[NewsItem]:
    limit = SECTION_LIMITS.get(section, 3)
    if section == "social_trends":
        def social_key(item: NewsItem) -> tuple[int, float]:
            text = f"{item.title} {item.summary}".lower()
            buzz = contains_any(text, ("tiktok", "instagram", "viral", "meme", "reels", "youtube", "shorts", "trend"))
            industry = contains_any(text, ("chart", "royalt", "publisher", "catalog", "label", "shazam"))
            return (0 if buzz and not industry else 1, -item.score)
        ordered = sorted(items, key=social_key)
    else:
        ordered = sorted(items, key=item_score_key, reverse=True)
    if section in {"music_ai_industry", "social_trends"} and len({item.source_name for item in ordered}) > 1:
        return mix_outlets(ordered, limit=min(5, limit), per_source=3)
    if section == "politics":
        return balance_politics(ordered)
    if section not in {"head_releases", "music_ai_industry", "social_trends", "culture_art"}:
        return ordered[:limit]
    source_names = {item.source_name for item in ordered}
    if len(source_names) <= 1:
        return ordered[:limit]
    counts: dict[str, int] = {}
    kept: list[NewsItem] = []
    for item in ordered:
        if counts.get(item.source_name, 0) >= 2:
            continue
        counts[item.source_name] = counts.get(item.source_name, 0) + 1
        kept.append(item)
        if len(kept) >= limit:
            break
    return kept


def enforce_report_limits(
    sections: dict[str, list[NewsItem]], max_items: int = MAX_REPORT_ITEMS,
) -> dict[str, list[NewsItem]]:
    fold_music_news(sections)
    limited = empty_report_sections()
    for section, items in sections.items():
        limited[section] = take_diverse(section, items)

    all_items: list[tuple[str, NewsItem]] = [
        (section, item)
        for section in REPORT_SECTION_ORDER
        if section not in {"holiday_events", "ops_suggestions"}
        for item in limited.get(section, [])
    ]
    if len(all_items) <= max_items:
        return limited

    keep_ids = {
        id(item)
        for _, item in sorted(
            all_items,
            key=lambda pair: (
                pair[1].score,
                pair[1].published_at.timestamp() if pair[1].published_at else 0,
            ),
            reverse=True,
        )[:max_items]
    }
    for section in limited:
        limited[section] = [item for item in limited[section] if id(item) in keep_ids]
    return limited


def editorial_select_sections(
    sections: dict[str, list[NewsItem]],
    state: dict[str, Any],
    diagnostics: list[str],
    audit: dict[str, Any] | None = None,
    health: ReportHealth | None = None,
) -> dict[str, list[NewsItem]]:
    health = health if health is not None else ReportHealth("")
    fallback = enforce_report_limits(sections)
    if not llm_is_configured():
        llm_failed(health, diagnostics, "editorial_selection", "模型配置不完整，请检查 OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL")
        return fallback

    candidate_items: list[NewsItem] = []
    for section in REPORT_SECTION_ORDER:
        if section in {"holiday_events", "ops_suggestions"}:
            continue
        candidate_items.extend(sections.get(section, []))
    if not candidate_items:
        return fallback

    payload_items: list[dict[str, Any]] = []
    id_to_item: dict[str, NewsItem] = {}
    for index, item in enumerate(candidate_items, start=1):
        item_id = f"item_{index}"
        id_to_item[item_id] = item
        payload_items.append(
            {
                "id": item_id,
                "section": item.section,
                "section_title": SECTION_TITLES.get(item.section, item.section),
                "source": item.source_name,
                "title": item.title,
                "summary": item.cn_summary if has_cjk(item.cn_summary) else heuristic_cn_summary(item),
                "score": round(item.score, 2),
                "business_score": round(item.business_score, 2),
                "score_reasons": item.score_reasons or [],
                "published_at": item.published_at.isoformat() if item.published_at else "",
                "link": item.link,
            }
        )

    system_prompt = (
        "你是海外新闻总编，只从候选里挑选，输出简体中文 JSON。"
        "固定栏目：头部发行、AI·产业动向、社媒热点、文化·艺术界、国际政坛。"
        "同一事件只保留一条。同一栏目不要多条同一峰会、同一战争或同一作品，尽量换成不同地区、不同事件。"
        "信源尽量分散，不要一个栏目全是同一家媒体。"
        "国际政坛不要整栏都是美国政治；有其他地区的候选时，至少保留不同地区。"
        "社媒热点优先平台功能、病毒传播和热帖；音乐产业新闻只在凑不满3条时才用。"
        "头部发行优先新歌、专辑、巡演和拉美、欧洲音乐市场的发行。"
        "普通明星八卦不要选，除非它已经在短视频平台扩散，或直接影响发行、版权、平台规则。"
        "summary_zh 保持一句要点，20 到 80 个汉字，不要改回导语，也不要扩成多句。"
        "cn_title 只是短标签。不要抒情，不要空话。总条数最多 36 条；候选不足时栏目可以少选。"
    )
    payload = {
        "items": payload_items,
        "section_limits": SECTION_LIMITS,
        "output_schema": {
            "items": [
                {
                    "id": "item_1",
                    "section": "head_releases",
                    "cn_title": "短标题",
                    "summary_zh": "20到80个汉字的一句要点",
                }
            ]
        },
    }
    result = call_llm_json(system_prompt, payload, state, diagnostics, "editorial_selection", health)
    if result is None:
        return fallback

    selected = result.get("items", [])
    if not isinstance(selected, list):
        llm_failed(health, diagnostics, "editorial_selection", "精选结果格式错误")
        return fallback

    refined = empty_report_sections()
    seen_links: set[str] = set()
    allowed_sections = {section for section in REPORT_SECTION_ORDER if section not in {"holiday_events", "ops_suggestions"}}
    for entry in selected:
        if not isinstance(entry, dict):
            llm_failed(health, diagnostics, "editorial_selection", "精选结果包含无效条目")
            continue
        item = id_to_item.get(str(entry.get("id", "")))
        if not item:
            llm_failed(health, diagnostics, "editorial_selection", "精选结果引用了不存在的新闻")
            continue
        if not isinstance(entry.get("cn_title"), str) or not has_cjk(entry["cn_title"]) or not isinstance(entry.get("summary_zh"), str) or not has_cjk(entry["summary_zh"]):
            llm_failed(health, diagnostics, "editorial_selection", "精选结果缺少有效中文标题、摘要")
            continue
        section = str(entry.get("section") or item.section)
        if section not in allowed_sections:
            section = item.section
        if len(refined[section]) >= SECTION_LIMITS.get(section, 3):
            continue
        link_key = normalize_whitespace(item.link) or normalize_title_key(item.title)
        if link_key in seen_links:
            continue
        seen_links.add(link_key)
        item.section = section
        item.cn_title = polish_chinese_text(
            normalize_whitespace(str(entry.get("cn_title", ""))) or display_item_title(item),
            headline=True,
        )
        summary_text = fit_key_line(normalize_whitespace(str(entry.get("summary_zh", ""))))
        if key_line_problems(summary_text, item.summary):
            summary_text = item.cn_summary if not key_line_problems(item.cn_summary, item.summary) else ""
        if not summary_text:
            continue
        item.cn_summary = summary_text
        refined[section].append(item)

    for section, min_count in SECTION_MIN_COUNTS.items():
        fallback_items = fallback.get(section, [])
        if not fallback_items:
            continue
        target_count = min(min_count, SECTION_LIMITS.get(section, min_count), len(fallback_items))
        if len(refined.get(section, [])) >= target_count:
            continue
        existing_keys = {
            normalize_whitespace(item.link) or normalize_title_key(item.title)
            for item in refined.get(section, [])
        }
        for item in fallback_items:
            link_key = normalize_whitespace(item.link) or normalize_title_key(item.title)
            if link_key in existing_keys:
                continue
            refined[section].append(item)
            existing_keys.add(link_key)
            if len(refined[section]) >= target_count:
                break

    refined = enforce_report_limits(refined)
    selected_count = sum(len(items) for items in refined.values())
    if selected_count < min(4, len(candidate_items)):
        llm_failed(health, diagnostics, "editorial_selection", "精选有效条目过少")
        return fallback

    if not selected:
        llm_failed(health, diagnostics, "editorial_selection", "精选结果为空")

    if audit is not None:
        audit["llm_selected"] = [
            audit_news_item(item)
            for section in REPORT_SECTION_ORDER
            if section not in {"holiday_events", "ops_suggestions"}
            for item in refined.get(section, [])
        ]
    return refined


def translate_holiday_name(
    name: str,
    state: dict[str, Any],
    diagnostics: list[str],
) -> str:
    holiday_map = {
        "Early May Bank Holiday": "五月初银行假日",
        "Spring Bank Holiday": "春季银行假日",
        "Summer Bank Holiday": "夏季银行假日",
        "Truman Day": "杜鲁门日",
        "Victoire 1945": "1945 胜利纪念日",
        "Victory in Europe Day": "欧洲胜利日",
        "Fiesta de la Comunidad de Madrid": "马德里自治区日",
        "Independence Day": "独立日",
        "Christmas Day": "圣诞节",
        "Christmas Eve": "圣诞夜",
        "New Year's Day": "元旦",
        "New Year's Eve": "跨年夜",
        "Good Friday": "耶稣受难日",
        "Easter Monday": "复活节星期一",
        "Easter Sunday": "复活节",
        "Labour Day": "劳动节",
        "May Day": "五一节",
        "Thanksgiving": "感恩节",
        "Thanksgiving Day": "感恩节",
        "Valentine's Day": "情人节",
        "Halloween": "万圣节",
        "All Saints' Day": "万圣节",
        "All Souls' Day": "万灵节",
        "St. Patrick's Day": "圣帕特里克节",
        "Martin Luther King Jr. Day": "马丁·路德·金纪念日",
        "Presidents' Day": "总统日",
        "Memorial Day": "阵亡将士纪念日",
        "Veterans Day": "退伍军人节",
        "Columbus Day": "哥伦布日",
        "Juneteenth": "六月节",
        "Canada Day": "加拿大日",
        "Bastille Day": "法国国庆日",
        "German Unity Day": "德国统一日",
        "Day of German Unity": "德国统一日",
        "National Day": "国庆日",
        "Republic Day": "共和国日",
        " Liberation Day": "解放日",
        "Epiphany": "主显节",
        "Ascension Day": "耶稣升天节",
        "Whit Monday": "圣灵降临节星期一",
        "Corpus Christi": "基督圣体圣血节",
        "Assumption of Mary": "圣母升天节",
        "Immaculate Conception": "圣母无染原罪节",
        "Feast of the Immaculate Conception": "圣母无染原罪节",
        "Day of the Dead": "亡灵节",
        "Día de los Muertos": "亡灵节",
        "Día de la Raza": "种族日",
        "Día de La Rioja": "里奥哈日",
        "Día de la Constitución": "宪法日",
        "Boxing Day": "节礼日",
        "Remembrance Day": "阵亡将士纪念日",
        "Armistice Day": "停战日",
        "St. Stephen's Day": "圣斯蒂芬日",
        "Black Friday": "黑色星期五",
        "Cyber Monday": "网络星期一",
    }
    if name in holiday_map:
        return holiday_map[name]
    translated = translate_text_to_zh(
        name,
        state=state,
        diagnostics=diagnostics,
        cache_namespace="holiday",
        record_errors=False,
    )
    # 只有真正翻译出中文时才返回翻译结果，否则返回原名
    if translated != name and has_cjk(translated):
        return translated
    return name


def contains_any(text: str, keywords: tuple[str, ...] | list[str]) -> bool:
    return any(keyword_matches(text, keyword) for keyword in keywords)


def matched_keywords(text: str, keywords: tuple[str, ...] | list[str]) -> list[str]:
    return [keyword for keyword in keywords if keyword_matches(text, keyword)]


def business_relevance_score(section: str, text: str) -> tuple[float, list[str]]:
    lowered = text.lower()
    score = 0.0
    reasons: list[str] = []

    core_matches = matched_keywords(lowered, BUSINESS_CORE_KEYWORDS)
    if core_matches:
        score += min(8.0, len(core_matches) * 1.4)
        reasons.append("业务核心词: " + ", ".join(core_matches[:5]))

    vanso_matches = matched_keywords(lowered, VANSO_RELEVANCE_KEYWORDS)
    if vanso_matches:
        score += min(4.0, len(vanso_matches) * 1.0)
        reasons.append("Vanso 相关: " + ", ".join(vanso_matches[:4]))

    vizasound_matches = matched_keywords(lowered, VIZASOUND_RELEVANCE_KEYWORDS)
    if vizasound_matches:
        score += min(5.0, len(vizasound_matches) * 1.2)
        reasons.append("Vizasound 相关: " + ", ".join(vizasound_matches[:4]))

    if section == "head_releases":
        if contains_any(lowered, HEAD_RELEASE_INCLUDE):
            score += 3.0
            reasons.append("发行动态")
        if matched_keywords(lowered, HEAD_RELEASE_PRIORITY_ARTISTS):
            score += 3.0
            reasons.append("头部艺人")

    if section == "music_news":
        if contains_any(lowered, ("album", "single", "tour", "chart", "k-pop", "j-pop", "comeback", "billboard", "festival", "song", "concert")):
            score += 5.0
            reasons.append("音乐资讯")

    if section == "music_ai_industry":
        if contains_any(lowered, ("royalty", "rights", "licensing", "copyright", "subscription", "distribution",
                                  "ai", "artificial intelligence", "music tech", "generative", "deepfake",
                                  "sync", "publishing", "label", "dsp", "catalog", "acquisition",
                                  "startup", "funding", "valuation", "streaming platform")):
            score += 3.0
            reasons.append("版权/分发/订阅/AI产业")

    if section == "social_trends":
        if contains_any(lowered, ("tiktok", "reels", "shorts", "viral", "challenge", "meme")) and contains_any(
            lowered,
            ("song", "music", "sound", "audio", "dance", "remix", "creator", "ai"),
        ):
            score += 4.0
            reasons.append("短内容传播")
        if contains_any(lowered, SOCIAL_FUN_KEYWORDS):
            score += 2.2
            reasons.append("可玩社媒话题")

    if section == "culture_art":
        if contains_any(lowered, ("soundtrack", "film score", "composer", "music video", "concert film", "musical", "song")):
            score += 4.0
            reasons.append("影音音乐联动")
        if contains_any(lowered, ("film", "movie", "cinema", "documentary", "animation", "anime",
                                  "cine", "película", "pelicula", "discos", "música", "musica", "cantante")):
            score += 1.4
            reasons.append("影视内容")
        if contains_any(lowered, ("tv", "series", "showrunner", "streaming series")):
            score += 1.2
            reasons.append("剧集内容")
        if contains_any(lowered, ("horror", "sci-fi", "fantasy", "thriller", "superhero", "video game adaptation")):
            score += 1.2
            reasons.append("类型片/游戏改编")
        if contains_any(lowered, ("adaptation", "prequel", "sequel", "remake", "reboot", "franchise")):
            score += 1.2
            reasons.append("IP 延展")
        if contains_any(lowered, ("actor", "actress", "director", "filmmaker", "screenwriter", "producer", "cast", "auteur")):
            score += 1.0
            reasons.append("主创/演员动态")
        if contains_any(lowered, ("festival", "cannes", "sundance", "venice", "berlin", "toronto", "tribeca", "sxsw", "locarno", "miffest")):
            score += 1.4
            reasons.append("影展/文化节")
        if contains_any(lowered, ("art", "artist", "gallery", "museum", "exhibition", "installation", "contemporary art")):
            score += 1.2
            reasons.append("艺术展览")
        if contains_any(lowered, CULTURE_FUN_KEYWORDS):
            score += 2.8
            reasons.append("文化借势潜力")

    if section == "politics":
        if contains_any(lowered, ("ai", "copyright", "licensing", "platform", "tiktok", "youtube", "trade", "tariff")):
            score += 4.0
            reasons.append("平台/政策影响")

    low_value_matches = matched_keywords(lowered, LOW_VALUE_KEYWORDS)
    if low_value_matches:
        score -= min(5.0, len(low_value_matches) * 1.5)
        reasons.append("低价值词: " + ", ".join(low_value_matches[:3]))

    return score, reasons


def passes_business_gate(section: str, text: str, business_score: float) -> bool:
    min_score = SECTION_MIN_BUSINESS_SCORES.get(section, 5.0)
    if business_score < min_score:
        return False
    if section == "politics":
        # 政治新闻不要求与业务强绑定，只要通过 min_score 即可入选
        return True
    if section == "social_trends":
        if contains_any(text, ("wordle", "crossword", "spelling bee", "quordle")):
            return False
        return contains_any(
            text,
            (
                "music",
                "song",
                "sound",
                "audio",
                "dance",
                "remix",
                "creator",
                "ai",
                "meme",
                "concert",
                "tiktok",
                "instagram",
                "youtube",
                "spotify",
                "copyright",
                "streaming",
                "algorithm",
                "influencer",
            ),
        )
    if section == "culture_art":
        return contains_any(
            text,
            (
                "music",
                "song",
                "soundtrack",
                "film score",
                "composer",
                "music video",
                "musical",
                "film",
                "movie",
                "tv",
                "trailer",
                "festival",
                "art",
                "museum",
                "exhibition",
                "documentary",
                "visual",
                "cine",
                "película",
                "pelicula",
                "discos",
                "música",
                "musica",
                "cantante",
            ),
        )
    if section == "music_ai_industry":
        # AI 产业动向：business_score ≥ 1.0 即可直接通过（已在上方 min_score 校验）
        # 额外放宽：若文章明确涉及 AI / 音乐产业关键词，也放行
        return True
    return True


def infer_release_tag(text: str) -> str:
    lowered = text.lower()
    if keyword_matches(lowered, "tour") or keyword_matches(lowered, "tour dates"):
        return "巡演"
    if keyword_matches(lowered, "festival") or keyword_matches(lowered, "lineup"):
        return "音乐节"
    if keyword_matches(lowered, "playlist") or keyword_matches(lowered, "setlist"):
        return "歌单"
    if keyword_matches(lowered, "live show") or keyword_matches(lowered, "live performance") or keyword_matches(lowered, "live debut") or keyword_matches(lowered, "premiere"):
        return "现场"
    if keyword_matches(lowered, "music video") or keyword_matches(lowered, "video") or keyword_matches(lowered, "mv") or keyword_matches(lowered, "visual"):
        return "MV"
    if keyword_matches(lowered, "album") or re.search(r"\bep\b|\blp\b", lowered):
        return "专辑"
    if keyword_matches(lowered, "teaser") or keyword_matches(lowered, "trailer") or keyword_matches(lowered, "pre-save"):
        return "预热"
    return "新歌"


def infer_music_news_tag(text: str) -> str:
    lowered = text.lower()
    if keyword_matches(lowered, "tour"):
        return "巡演"
    if keyword_matches(lowered, "festival"):
        return "音乐节"
    if keyword_matches(lowered, "chart"):
        return "榜单"
    if keyword_matches(lowered, "album") or keyword_matches(lowered, "single"):
        return "发行动态"
    return "行业资讯"


def infer_ai_tag(text: str) -> str:
    lowered = text.lower()
    if keyword_matches(lowered, "price") or keyword_matches(lowered, "pricing") or keyword_matches(lowered, "subscription"):
        return "订阅价格"
    if keyword_matches(lowered, "ai") or keyword_matches(lowered, "artificial intelligence"):
        return "AI"
    if keyword_matches(lowered, "streaming"):
        return "流媒体"
    return "产业"


def infer_social_tag(text: str) -> str:
    lowered = text.lower()
    if keyword_matches(lowered, "meme"):
        return "Meme"
    if keyword_matches(lowered, "viral"):
        return "Viral"
    if keyword_matches(lowered, "tiktok"):
        return "TikTok"
    if keyword_matches(lowered, "instagram"):
        return "Instagram"
    return "平台热议"


def infer_culture_tag(text: str) -> str:
    lowered = text.lower()
    if keyword_matches(lowered, "soccer") or keyword_matches(lowered, "football"):
        return "足球"
    if keyword_matches(lowered, "film") or keyword_matches(lowered, "movie") or keyword_matches(lowered, "trailer"):
        return "电影"
    if keyword_matches(lowered, "art") or keyword_matches(lowered, "museum") or keyword_matches(lowered, "exhibition"):
        return "艺术"
    return "跨界文化"


def infer_politics_tag(text: str) -> str:
    lowered = text.lower()
    if keyword_matches(lowered, "election"):
        return "选举"
    if keyword_matches(lowered, "war"):
        return "地缘政治"
    if keyword_matches(lowered, "tariff") or keyword_matches(lowered, "trade"):
        return "政策"
    return "政治热点"


def item_tag(section: str, text: str) -> str:
    if section == "head_releases":
        return infer_release_tag(text)
    if section == "music_news":
        return infer_music_news_tag(text)
    if section == "music_ai_industry":
        return infer_ai_tag(text)
    if section == "social_trends":
        return infer_social_tag(text)
    if section == "culture_art":
        return infer_culture_tag(text)
    if section == "politics":
        return infer_politics_tag(text)
    return "动态"


def item_age_in_days(item_dt: datetime | None, report_dt: datetime) -> float:
    if item_dt is None:
        return 999.0
    delta = report_dt - item_dt.astimezone(report_dt.tzinfo)
    return delta.total_seconds() / 86400


def score_item(source: FeedSource, item: dict[str, Any], report_dt: datetime) -> float:
    text = f"{item['title']} {item['summary']}".lower()
    age_days = max(item_age_in_days(item["published_at"], report_dt), 0)
    freshness = max(0.0, 20.0 - age_days * 8.0)
    keyword_bonus = 0.0
    if source.include_keywords:
        keyword_bonus += sum(
            1.8 for keyword in source.include_keywords if keyword_matches(text, keyword)
        )
    if source.exclude_keywords:
        keyword_bonus -= sum(
            2.5 for keyword in source.exclude_keywords if keyword_matches(text, keyword)
        )
    if source.section == "head_releases":
        keyword_bonus += sum(
            6.0 for artist in HEAD_RELEASE_PRIORITY_ARTISTS if keyword_matches(text, artist)
        )
    return source.priority + freshness + keyword_bonus


def filter_items_for_source(
    source: FeedSource,
    feed_items: list[dict[str, Any]],
    report_dt: datetime,
    *,
    window_hours: int | None = None,
    item_limit: int | None = None,
) -> list[NewsItem]:
    selected: list[NewsItem] = []
    for item in feed_items:
        title = item["title"]
        summary = item["summary"]
        link = item["link"]
        if not title or not link:
            continue

        full_text = f"{title} {summary}"
        include_text = (
            full_text
            if source.section in {"social_trends", "music_ai_industry"} or source.key.endswith("_head_release")
            else full_text
        )
        if source.include_keywords and not contains_any(include_text, source.include_keywords):
            continue
        if source.exclude_keywords and contains_any(full_text, source.exclude_keywords):
            continue
        if contains_any(full_text, ("wordle", "crossword", "spelling bee", "quordle", "trivia quiz", "cmu selects")):
            continue
        if source.section == "social_trends" and contains_any(
            full_text, ("best gadgets", "gift guide", "prime day", "nfl", "nba", "crypto", "casino", "gambling", "best video games", "best games"),
        ):
            continue
        if source.key == "soompi" and source.include_keywords and not contains_any(title, source.include_keywords):
            continue
        if source.section in {"head_releases", "music_news"} and contains_any(
            full_text,
            ("burglar", "burglars", "thief", "thieves", "jumps from", "jump from a window",
             "cmu selects", "honest playlist", "playlist", "racist comment", "racist comments"),
        ):
            continue

        if source.key == "billboard" and "/music/" not in link:
            continue
        if source.key == "billboard_head_release" and "/music/" not in link:
            continue
        if source.key == "mashable" and not contains_any(full_text, source.include_keywords):
            continue
        if source.key == "mbw" and not contains_any(full_text, source.include_keywords):
            continue
        if source.key.endswith("_head_release") and contains_any(
            full_text,
            (
                "cancel concert",
                "hospitalized",
                "shot",
                "critic",
                "statement",
                "lawsuit",
                "prison release",
                "release from prison",
            ),
        ):
            continue

        hours = source.freshness_hours if window_hours is None else window_hours
        if source.section == "politics" and window_hours is None:
            hours = max(hours, 72)
        if not is_item_in_report_window(
            item["published_at"], report_dt, hours=hours,
        ):
            continue

        age_days = item_age_in_days(item["published_at"], report_dt)
        if age_days > max(source.max_age_days, hours / 24):
            continue

        if source.section in {"head_releases", "music_news"} and not contains_any(full_text, HEAD_SECTION_CORE):
            continue
        if source.section == "head_releases" and not contains_any(full_text, HEAD_RELEASE_INCLUDE):
            if not source.key.endswith("_head_release"):
                continue

        business_score, score_reasons = business_relevance_score(source.section, full_text)
        if not passes_business_gate(source.section, full_text, business_score):
            continue

        tag = item_tag(source.section, full_text)
        score = score_item(source, item, report_dt) + business_score
        selected.append(
            NewsItem(
                source_key=source.key,
                source_name=source.name,
                section=source.section,
                title=title,
                link=link,
                summary=summary,
                published_at=item["published_at"],
                priority=source.priority,
                tag=tag,
                score=score,
                business_score=business_score,
                score_reasons=score_reasons,
            )
        )

    selected.sort(
        key=lambda item: (
            item.score,
            item.published_at.timestamp() if item.published_at else 0,
        ),
        reverse=True,
    )

    unique: list[NewsItem] = []
    seen: set[str] = set()
    for item in selected:
        dedupe_key = hashlib.md5(
            f"{item.section}|{normalize_title_key(item.title)}".encode("utf-8")
        ).hexdigest()
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        unique.append(item)
        if len(unique) >= (source.max_items if item_limit is None else item_limit):
            break
    return unique


def audit_feed_item(source: FeedSource, item: dict[str, Any], report_dt: datetime) -> dict[str, Any]:
    full_text = f"{item.get('title', '')} {item.get('summary', '')}"
    business_score, reasons = business_relevance_score(source.section, full_text)
    published_at = item.get("published_at")
    in_window = is_item_in_report_window(published_at, report_dt, hours=source.freshness_hours)
    return {
        "source_key": source.key,
        "source_name": source.name,
        "section": source.section,
        "section_title": SECTION_TITLES.get(source.section, source.section),
        "title": item.get("title", ""),
        "link": item.get("link", ""),
        "published_at": published_at.isoformat() if published_at else "",
        "in_report_window": in_window,
        "business_score": round(business_score, 2),
        "score_reasons": reasons,
    }


def audit_news_item(item: NewsItem) -> dict[str, Any]:
    return {
        "source_key": item.source_key,
        "source_name": item.source_name,
        "section": item.section,
        "section_title": SECTION_TITLES.get(item.section, item.section),
        "title": item.title,
        "cn_title": display_item_title(item),
        "link": item.link,
        "published_at": item.published_at.isoformat() if item.published_at else "",
        "tag": item.tag,
        "score": round(item.score, 2),
        "business_score": round(item.business_score, 2),
        "score_reasons": item.score_reasons or [],
    }


def fetch_section_items(
    report_dt: datetime,
    diagnostics: list[str],
    audit: dict[str, Any] | None = None,
) -> dict[str, list[NewsItem]]:
    sections: dict[str, list[NewsItem]] = {
        section: []
        for section in SECTION_TITLES
        if section not in {"holiday_events", "ops_suggestions"}
    }

    if audit is not None:
        audit.setdefault("raw_candidates", [])
        audit.setdefault("filtered_candidates", [])
        audit.setdefault("scored_candidates", [])
        audit.setdefault("final_selected", [])

    reserve: dict[str, list[NewsItem]] = {section: [] for section in sections}

    def process_source(source: FeedSource) -> tuple[str, list[NewsItem], list[NewsItem], list[dict[str, Any]], str | None]:
        try:
            feed_text = fetch_text(source.url)
            feed_items = parse_feed_items(feed_text)
            raw_items = [audit_feed_item(source, item, report_dt) for item in feed_items]
            items = filter_items_for_source(source, feed_items, report_dt)
            reserve_hours = 168 if source.section == "politics" else 96
            wider = filter_items_for_source(
                source, feed_items, report_dt, window_hours=reserve_hours, item_limit=8,
            )
            chosen = {item.link for item in items}
            extra = [item for item in wider if item.link not in chosen]
            return source.section, items, extra, raw_items, None
        except (
            urllib.error.URLError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
            ET.ParseError,
            TimeoutError,
            ValueError,
        ) as exc:
            return source.section, [], [], [], f"{source.name} 抓取失败: {exc}"

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(process_source, source) for source in FEED_SOURCES]
        for future in concurrent.futures.as_completed(futures):
            section, items, extra, raw_items, error = future.result()
            reserve[section].extend(extra)
            if audit is not None:
                audit["raw_candidates"].extend(raw_items)
                audit["filtered_candidates"].extend(audit_news_item(item) for item in items)
            sections[section].extend(items)
            if error:
                diagnostics.append(error)

    for section, items in sections.items():
        items.sort(
            key=lambda item: (
                item.score,
                item.published_at.timestamp() if item.published_at else 0,
            ),
            reverse=True,
        )
        deduped: list[NewsItem] = []
        seen_titles: set[str] = set()
        for item in items:
            title_key = normalize_title_key(item.title)
            if title_key in seen_titles:
                continue
            seen_titles.add(title_key)
            deduped.append(item)
        section_limit = SECTION_LIMITS.get(section, 3)
        sections[section] = deduped[:section_limit]
        if audit is not None:
            audit["scored_candidates"].extend(audit_news_item(item) for item in deduped)
            audit["final_selected"].extend(audit_news_item(item) for item in sections[section])
    if audit is not None:
        audit["backfill_pool"] = reserve
    return sections


def fetch_holiday_items(
    report_date: date,
    state: dict[str, Any],
    diagnostics: list[str],
) -> dict[str, list[dict[str, Any]]]:
    grouped_items: dict[str, list[dict[str, Any]]] = {"today": [], "week": [], "advance": []}

    years = [report_date.year]
    if report_date.month >= 11:
        years.append(report_date.year + 1)

    def fetch_country_holidays(country: str, year: int) -> tuple[list[dict[str, Any]], str | None]:
        url = f"https://date.nager.at/api/v3/PublicHolidays/{year}/{country}"
        try:
            data = fetch_json(url, timeout=12)
        except (
            urllib.error.URLError,
            TimeoutError,
            http.client.HTTPException,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
            json.JSONDecodeError,
            ValueError,
        ) as exc:
            return [], f"Nager.Date {country}-{year} 抓取失败: {exc}"
        return data, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = [
            executor.submit(fetch_country_holidays, country, year)
            for country in HOLIDAY_COUNTRIES
            for year in years
        ]
        for future in concurrent.futures.as_completed(futures):
            data, error = future.result()
            if error:
                diagnostics.append(error)
                continue
            for holiday in data:
                country = holiday.get("countryCode")
                holiday_date = date.fromisoformat(holiday["date"])
                days_left = (holiday_date - report_date).days
                # 展示范围：今天(0)、未来7天、以及25-35天预警
                if not (0 <= days_left <= 7 or 25 <= days_left <= 35):
                    continue
                name = holiday.get("localName") or holiday.get("name")
                english_name = holiday.get("name") or ""
                holiday_text = f"{name} {english_name}"
                # 宽松过滤：只要能匹配任一关键词，或 days_left==0（今日节日必须显示）
                if days_left > 0 and not contains_any(holiday_text, HOLIDAY_VALUE_KEYWORDS):
                    continue
                if days_left == 0:
                    bucket = "today"
                elif days_left <= 7:
                    bucket = "week"
                else:
                    bucket = "advance"
                action = (
                    "今天是节日当天，建议今天确认社媒祝福推文、专题页和本地化 Push。"
                    if days_left == 0
                    else (
                        "今天就要确认倒计时文案、专题页封面与本地社媒发布时间。"
                        if days_left <= 7
                        else "适合启动节日歌单、情绪化选题和本地化物料排期。"
                    )
                )
                grouped_items[bucket].append(
                    {
                        "country": country,
                        "country_name": COUNTRY_NAMES.get(country, country),
                        "name": name,
                        "name_cn": translate_holiday_name(name, state, diagnostics),
                        "english_name": english_name,
                        "date": holiday_date,
                        "days_left": days_left,
                        "tag": "今日节日" if days_left == 0 else ("7天内提醒" if days_left <= 7 else "25-35天预警"),
                        "source_name": "Nager.Date",
                        "link": f"https://date.nager.at/api/v3/PublicHolidays/{holiday_date.year}/{country}",
                        "recommended_action": action,
                    }
                )

    for bucket, bucket_items in grouped_items.items():
        bucket_items.sort(key=lambda item: (item["days_left"], item["country"]))
        unique: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in bucket_items:
            key = f"{item['country']}|{item['date']}|{item['english_name']}"
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)
        # 今日节日最多8条，近期节日最多10条，预警最多6条
        limit = 8 if bucket == "today" else (10 if bucket == "week" else 6)
        grouped_items[bucket] = unique[:limit]
    return grouped_items


def extract_price_offers(raw_html: str, plans: list[str]) -> list[str]:
    cleaned = clean_html(raw_html)
    offers: list[str] = []
    for plan in plans:
        pattern = re.compile(
            rf"({re.escape(plan)}[^$]{{0,80}}\$[0-9]+(?:\.[0-9]{{2}})?(?:[^A-Za-z0-9]{{0,10}}(?:/month|a month|/mo|per month))?)",
            re.I,
        )
        for match in pattern.finditer(cleaned):
            offer = normalize_whitespace(match.group(1))
            if offer not in offers:
                offers.append(offer)
                break

    if offers:
        return offers

    generic = re.findall(
        r"([A-Za-z][A-Za-z\s]{0,30}\$[0-9]+(?:\.[0-9]{2})?(?:\s*(?:/month|a month|/mo|per month))?)",
        cleaned,
        flags=re.I,
    )
    deduped: list[str] = []
    for offer in generic:
        offer = normalize_whitespace(offer)
        if offer not in deduped:
            deduped.append(offer)
    return deduped[:6]


def fetch_price_alerts(
    report_dt: datetime, state: dict[str, Any], diagnostics: list[str]
) -> list[dict[str, Any]]:
    snapshots = state.setdefault("price_snapshots", {})
    alerts: list[dict[str, Any]] = []

    def process_tracker(tracker: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
        try:
            raw_html = fetch_text(tracker["url"])
        except (
            urllib.error.URLError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as exc:
            return None, None, f"{tracker['name']} 抓取失败: {exc}"

        offers = extract_price_offers(raw_html, tracker["plans"])
        offer_blob = " ".join(offers).lower()
        if not offers or any(token in offer_blob for token in ("sign up", "log in", "download", "support")):
            return None, None, f"{tracker['name']} 未识别到价格结构"

        fingerprint = hashlib.sha256("\n".join(offers).encode("utf-8")).hexdigest()
        previous = snapshots.get(tracker["key"])
        alert: dict[str, Any] | None = None
        if previous and previous.get("fingerprint") != fingerprint:
            alert = {
                "service": tracker["name"],
                "tag": "订阅价格",
                "before": previous.get("offers", []),
                "after": offers,
                "captured_at": report_dt.isoformat(),
                "link": tracker["source_url"],
            }

        snapshot = {
            "key": tracker["key"],
            "service": tracker["name"],
            "offers": offers,
            "fingerprint": fingerprint,
            "captured_at": report_dt.isoformat(),
        }
        return alert, snapshot, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(process_tracker, tracker) for tracker in PRICE_TRACKERS]
        for future in concurrent.futures.as_completed(futures):
            alert, snapshot, error = future.result()
            if error:
                diagnostics.append(error)
            if alert:
                alerts.append(alert)
            if snapshot:
                snapshots[snapshot["key"]] = {
                    "service": snapshot["service"],
                    "offers": snapshot["offers"],
                    "fingerprint": snapshot["fingerprint"],
                    "captured_at": snapshot["captured_at"],
                }

    return alerts


def format_date_cn(value: date) -> str:
    return f"{value.year:04d}-{value.month:02d}-{value.day:02d}"


def format_report_date(value: date) -> str:
    return f"{value.year:04d}.{value.month:02d}.{value.day:02d}"


def format_date_short(value: date | None) -> str:
    if value is None:
        return ""
    return f"{value.month}/{value.day}"


def trim_title(title: str, max_len: int = 110) -> str:
    if len(title) <= max_len:
        return title
    return title[: max_len - 1].rstrip() + "…"


def trim_headline(title: str, max_len: int = 56) -> str:
    """Shorten a headline on a clause boundary, without an ellipsis."""
    title = polish_chinese_text(title, headline=True)
    if len(title) <= max_len:
        return title
    cut = title[:max_len]
    for separator in ("。", "，", "、", "；", "：", " "):
        index = cut.rfind(separator)
        if index >= int(max_len * 0.55):
            cut = cut[:index]
            break
    return cut.rstrip("，、；： ")


def display_item_title(item: NewsItem) -> str:
    if item.cn_title and has_cjk(item.cn_title):
        return trim_headline(item.cn_title)
    if item.cn_summary and has_cjk(item.cn_summary):
        return trim_headline(first_sentence(item.cn_summary, 42))
    return normalize_whitespace(item.title)


def markdown_source(item: NewsItem) -> str:
    return normalize_whitespace(item.source_name)


def drop_repeated_lead(text: str) -> str:
    for size in (16, 12, 8):
        start = 0
        while start + size * 2 <= len(text):
            chunk = text[start:start + size]
            if chunk.strip():
                repeat = text.find(chunk, start + size)
                if repeat != -1:
                    return text[:repeat].strip(" ，、；")
            start += 4
    return text


def complete_sentences(text: str, limit: int = 2) -> str:
    parts = re.split(r"(?<=[。！？])", text or "")
    kept: list[str] = []
    dangling = ("由于。", "而且。", "以及。", "和。", "的。", "在。", "为。")
    for part in parts:
        part = part.strip()
        if not part or part[-1] not in "。！？":
            break
        if part.endswith(dangling) or re.match(r"^[0-9(（]", part):
            continue
        if "了解更多" in part or "阅读更多" in part:
            continue
        if len(re.findall(r"[\u4e00-\u9fff]", part)) < 12:
            continue
        kept.append(part)
        if len(kept) >= limit:
            break
    return "".join(kept)


def concise_item_summary(item: NewsItem) -> str:
    line = fit_key_line(item.cn_summary)
    if key_line_problems(line, item.summary):
        return ""
    return line


def default_why_it_matters(item: NewsItem) -> str:
    if item.section == "head_releases":
        return "可直接影响首页资源位、新歌提醒和艺人相关内容的点击效率。"
    if item.section == "music_ai_industry":
        return "涉及平台规则、版权、分发或 AI 工具能力，容易影响中短期运营判断。"
    if item.section == "social_trends":
        return "能帮助判断短视频平台的音频传播方向和内容模版。"
    return "适合做轻量借势或作为排期背景信息参考。"


def default_action_hint(item: NewsItem) -> str:
    if item.section == "head_releases":
        return "今天可同步准备推荐位、Push 和艺人页聚合素材。"
    if item.section == "music_ai_industry":
        return "今天可整理成一条平台观察，顺带校对站内相关话术。"
    if item.section == "social_trends":
        return "今天可拆出短视频脚本、BGM 推荐或跟梗文案模版。"
    return "今天可评估是否值得做借势图文、歌单或轻专题。"


def infer_social_platform(item: NewsItem) -> str:
    text = f"{item.title} {item.summary}".lower()
    if "tiktok" in text:
        return "TikTok"
    if "instagram" in text or "reels" in text:
        return "Instagram / Reels"
    if "youtube" in text or "shorts" in text:
        return "YouTube / Shorts"
    return item.source_name


def infer_social_stage(item: NewsItem) -> str:
    text = f"{item.title} {item.summary}".lower()
    if contains_any(text, ("surges", "viral", "breakout", "explodes", "trend")):
        return "上升 / 爆发"
    if contains_any(text, ("launch", "beta", "preview", "predict")):
        return "预热 / 观察"
    return "持续发酵"


def section_item_lines(item: NewsItem, mode: str) -> list[str]:
    detail = concise_item_summary(item)
    if not detail:
        return []
    headline = polish_chinese_text(item.cn_title or "", headline=True)
    if not has_cjk(headline) or headline == detail:
        headline = polish_chinese_text(first_sentence(item.title, 28), headline=True) or item.source_name
    if "｜" not in headline:
        headline = f"{item.source_name}｜{headline}"
    source = markdown_source(item)
    link = normalize_whitespace(item.link)
    source_line = f"来源：[{source}]({link})" if link else f"来源：{source}"
    return [f"• {headline}", detail, source_line]


def render_news_items(items: list[NewsItem]) -> str:
    """Three lines per item, one newline between items. Blank lines become large gaps in Feishu."""
    blocks = []
    for item in items:
        lines = section_item_lines(item, "standard")
        if not lines:
            continue
        lines[0] = f"**{lines[0]}**"
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


def holiday_group_title(bucket: str) -> str:
    if bucket == "today":
        return "今日节日"
    if bucket == "week":
        return "7天内提醒"
    return "25-35天预警"


def holiday_to_markdown_line(item: dict[str, Any]) -> str:
    original_name = item["name"]
    name_cn = item.get("name_cn") or ""
    country = item["country_name"]
    date_str = format_date_short(item["date"])
    days_left = item["days_left"]
    if days_left == 0:
        timing = f"{date_str}（今天）"
    elif days_left == 1:
        timing = f"{date_str}（明天）"
    else:
        timing = f"{date_str}（D-{days_left}）"
    # 同时显示原名和中文翻译（当两者不同时）
    if name_cn and name_cn != original_name:
        display_name = f"{original_name}（{name_cn}）"
    else:
        display_name = original_name
    return f"• {display_name}·{country} — {timing}"


def price_alert_to_markdown_line(item: dict[str, Any]) -> str:
    before = " / ".join(item["before"]) if item["before"] else "无历史快照"
    after = " / ".join(item["after"])
    return f"• {item['service']} 订阅价格变化，旧价格 {before}，当前 {after} — [{item['service']}]({item['link']})"


def fallback_action_plan(
    report_date: date,
    sections: dict[str, list[NewsItem]],
    holidays: dict[str, list[dict[str, Any]]],
    price_alerts: list[dict[str, Any]],
) -> dict[str, list[str]]:
    plan = {
        "app_actions": [],
        "social_actions": [],
        "localization_actions": [],
        "watchouts": [],
    }

    if sections["head_releases"]:
        item = sections["head_releases"][0]
        plan["app_actions"].append(
            f"围绕“{trim_title(display_item_title(item), 34)}”安排首页推荐位、站内 Banner 和新歌提醒。"
        )
    if sections["music_ai_industry"]:
        item = sections["music_ai_industry"][0]
        plan["app_actions"].append(
            f"把“{trim_title(display_item_title(item), 34)}”转成一条平台观察或创作者教程选题，补到下午内容池。"
        )
    if sections["social_trends"]:
        item = sections["social_trends"][0]
        plan["social_actions"].append(
            f"围绕“{trim_title(display_item_title(item), 34)}”拆 1 条短视频脚本和 1 版跟梗文案，优先试 TikTok / IG Reels。"
        )
    if sections["culture_art"]:
        item = sections["culture_art"][0]
        plan["social_actions"].append(
            f"把“{trim_title(display_item_title(item), 34)}”转成跨界 BGM 或影视联动内容，适合晚间发一条轻量图文。"
        )
    if holidays["advance"]:
        holiday = holidays["advance"][0]
        plan["localization_actions"].append(
            f"为 {holiday['country_name']} 的 {holiday.get('name_cn') or holiday['name']} 提前准备节日歌单、封面和本地化 Push。"
        )
    if holidays["week"] or holidays["today"]:
        urgent_items = holidays["today"] or holidays["week"]
        holiday = urgent_items[0]
        plan["localization_actions"].append(
            f"{holiday['country_name']} 的 {holiday.get('name_cn') or holiday['name']} 已进入 D-{holiday['days_left']}，今天就要敲定倒计时文案和上线时间。"
        )
    if price_alerts:
        item = price_alerts[0]
        plan["watchouts"].append(
            f"{item['service']} 价格已变化，记得同步检查转化文案、对比页和社媒话术。"
        )
    if sections["politics"]:
        item = sections["politics"][0]
        plan["watchouts"].append(
            f"“{trim_title(display_item_title(item), 30)}”只适合轻量借势，建议保持中性语气，避免过度政治化表达。"
        )

    if not any(plan.values()):
        plan["watchouts"].append(
            f"{format_date_cn(report_date)} 暂无高优先级海外事件，建议维持常规发行观察与 24 小时热点轮巡。"
        )
    return {key: value[:3] for key, value in plan.items()}


def generate_action_plan(
    report_date: date,
    sections: dict[str, list[NewsItem]],
    holidays: dict[str, list[dict[str, Any]]],
    price_alerts: list[dict[str, Any]],
    state: dict[str, Any],
    diagnostics: list[str],
    health: ReportHealth,
) -> dict[str, list[str]]:
    fallback = fallback_action_plan(report_date, sections, holidays, price_alerts)
    if not llm_is_configured():
        llm_failed(health, diagnostics, "action_plan", "模型配置不完整，请检查 OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL")
        return fallback

    serialized_holidays = {
        bucket: [
            {
                **item,
                "date": format_date_cn(item["date"]),
            }
            for item in bucket_items
        ]
        for bucket, bucket_items in holidays.items()
        if bucket in ("today", "week", "advance")
    }
    payload = {
        "report_date": format_date_cn(report_date),
        "head_releases": [
            {"title": display_item_title(item), "summary": item.cn_summary, "market": item.market_hint}
            for item in sections["head_releases"][:3]
        ],
        "music_ai_industry": [
            {"title": display_item_title(item), "summary": item.cn_summary, "market": item.market_hint}
            for item in sections["music_ai_industry"][:3]
        ],
        "social_trends": [
            {"title": display_item_title(item), "summary": item.cn_summary, "market": item.market_hint}
            for item in sections["social_trends"][:3]
        ],
        "holidays": serialized_holidays,
        "price_alerts": price_alerts[:2],
        "output_schema": {
            "app_actions": ["1-2条字符串，每条不超过45字"],
            "social_actions": ["1-2条字符串，每条不超过45字"],
            "localization_actions": ["0-1条字符串，每条不超过45字"],
            "watchouts": ["0-1条字符串，每条不超过45字"],
        },
    }
    system_prompt = (
        "你是海外音乐平台运营负责人。"
        "请把当日资讯整理成极简运营建议，严格按输入 output_schema 返回一个 JSON 对象。"
        "对象必须包含 app_actions、social_actions、localization_actions、watchouts 四个原样英文键。"
        "每个键的值必须是简体中文字符串数组；无建议时使用空数组 []，不可省略键或改成其他字段。"
        "数组元素只允许一句建议字符串，不要嵌套对象或 priority/time_window/owner/details/success_check。"
        "每条点名当天新闻里的作品、平台或市场，只写一件可执行的事。不要口号，不要重复新闻正文。总建议数控制在 3 到 5 条。"
    )
    result = call_llm_json(system_prompt, payload, state, diagnostics, "action_plan", health)
    if result is None:
        return fallback

    plan: dict[str, list[str]] = {}
    for key in ("app_actions", "social_actions", "localization_actions", "watchouts"):
        raw_items = result.get(key, [])
        if not isinstance(raw_items, list) or any(not isinstance(item, str) or not has_cjk(item) for item in raw_items):
            llm_failed(health, diagnostics, "action_plan", "运营建议返回格式错误")
            plan[key] = []
            continue
        cleaned = [normalize_action_plan_text(item) for item in raw_items]
        cleaned = [item for item in cleaned if item]
        plan[key] = cleaned[:3]
    if not any(plan.values()):
        llm_failed(health, diagnostics, "action_plan", "运营建议没有有效内容")
    return plan


def build_top_signals(
    sections: dict[str, list[NewsItem]],
    holidays: dict[str, list[dict[str, Any]]],
    price_alerts: list[dict[str, Any]],
) -> list[str]:
    candidates: list[tuple[float, str]] = []
    for section, weight in (
        ("head_releases", 4.0),
        ("music_ai_industry", 3.6),
        ("social_trends", 3.2),
    ):
        if sections[section]:
            item = sections[section][0]
            line = f"{SECTION_TITLES[section]}：{trim_title(display_item_title(item), 38)}"
            if item.why_it_matters:
                line += f"；{trim_title(item.why_it_matters, 36)}"
            candidates.append((item.score + weight, line))
    if price_alerts:
        candidates.append(
            (
                95.0,
                f"平台价格：{price_alerts[0]['service']} 价格快照出现变化，适合今天检查转化文案。",
            )
        )
    if holidays["week"] or holidays["today"]:
        urgent_items = holidays["today"] or holidays["week"]
        holiday = urgent_items[0]
        candidates.append(
            (
                94.0 - holiday["days_left"],
                f"节庆临期：{holiday['country_name']} 的 {holiday.get('name_cn') or holiday['name']} 进入 D-{holiday['days_left']} 窗口。",
            )
        )
    if holidays["advance"]:
        holiday = holidays["advance"][0]
        candidates.append(
            (
                85.0 - holiday["days_left"] / 2,
                f"节庆预警：{holiday['country_name']} 的 {holiday.get('name_cn') or holiday['name']} 距今 {holiday['days_left']} 天，可启动排期。",
            )
        )
    candidates.sort(key=lambda value: value[0], reverse=True)
    return [line for _, line in candidates[:3]]


def normalize_action_plan_text(item: Any) -> str:
    if isinstance(item, dict):
        risk = normalize_whitespace(str(item.get("risk", "")))
        today_action = normalize_whitespace(str(item.get("today_action", "")))
        action = normalize_whitespace(str(item.get("action", "")))
        if risk and today_action:
            return trim_title(f"{risk}；{today_action}", 70)
        if action:
            return trim_title(action, 60)
        for key in ("suggestion", "title", "scene"):
            value = normalize_whitespace(str(item.get(key, "")))
            if value:
                return trim_title(value, 60)
        return ""
    if isinstance(item, list):
        return trim_title("；".join(normalize_whitespace(str(part)) for part in item if normalize_whitespace(str(part))), 60)
    return trim_title(normalize_whitespace(str(item)), 60)


def action_plan_to_markdown_lines(action_plan: dict[str, list[str]]) -> list[str]:
    section_labels = [
        ("app_actions", "App内动作"),
        ("social_actions", "社媒动作"),
        ("localization_actions", "本地化动作"),
        ("watchouts", "注意事项"),
    ]
    lines: list[str] = []
    for key, label in section_labels:
        items = [normalize_action_plan_text(item) for item in action_plan.get(key, [])]
        items = [item for item in items if item]
        if not items:
            continue
        for item in items[:2]:
            lines.append(f"• {label}：{item}")
    return lines


def holiday_lines(holidays: dict[str, list[dict[str, Any]]]) -> list[str]:
    lines: list[str] = []
    for bucket in ("today", "week", "advance"):
        items = holidays.get(bucket, [])
        if not items:
            continue
        lines.append(f"  {holiday_group_title(bucket)}")
        lines.extend(f"  {holiday_to_markdown_line(item)}" for item in items)
    return lines


def section_markdown_blocks(
    sections: dict[str, list[NewsItem]],
    holidays: dict[str, list[dict[str, Any]]],
    price_alerts: list[dict[str, Any]],
    action_plan: dict[str, list[str]] | None,
) -> list[tuple[str, str]]:
    """Section heading and body, in report order. Empty news sections are omitted."""
    blocks: list[tuple[str, str]] = []
    for section in REPORT_SECTION_ORDER:
        if section == "ops_suggestions":
            continue
        lines: list[str] = []
        if section == "holiday_events":
            lines.extend(line.strip() for line in holiday_lines(holidays))
        elif section == "music_ai_industry":
            rendered = render_news_items(sections.get(section, []))
            if rendered:
                lines.extend(rendered.split("\n"))
            lines.extend(price_alert_to_markdown_line(item) for item in price_alerts)
        else:
            rendered = render_news_items(sections.get(section, []))
            if rendered:
                lines.extend(rendered.split("\n"))
        lines = [line for line in lines if line.strip()]
        if not lines:
            continue
        blocks.append((SECTION_HEADINGS[section], "\n".join(lines)))
    return blocks


def tight_markdown(text: str) -> str:
    return "\n".join(line.strip() for line in text.split("\n") if line.strip())


def markdown_block(content: str) -> dict[str, Any]:
    return {"tag": "markdown", "content": tight_markdown(content)}


def lark_div(content: str) -> dict[str, Any]:
    return {"tag": "div", "text": {"tag": "lark_md", "content": content}}


def classic_card_payload(title: str, blocks: list[tuple[str, str]], footer: str) -> dict[str, Any]:
    """Classic interactive card. One markdown element per section, no schema 2.0 field."""
    elements: list[dict[str, Any]] = []
    for heading, body in blocks:
        body = tight_markdown(body)
        if not heading.strip() or not body:
            continue
        if elements:
            elements.append({"tag": "hr"})
        elements.append(markdown_block(f"**{heading}**\n{body}"))
    if not elements:
        elements.append(markdown_block("今日无合格新闻。"))
    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "template": "blue",
                "title": {"tag": "plain_text", "content": title[:120]},
            },
            "elements": elements,
        },
    }


def build_card_payload(
    report_dt: datetime,
    sections: dict[str, list[NewsItem]],
    holidays: dict[str, list[dict[str, Any]]],
    price_alerts: list[dict[str, Any]],
    action_plan: dict[str, list[str]] | None = None,
    notice: str = "",
) -> dict[str, Any]:
    title = f"海外舆情日报 · {format_date_cn(report_dt.date())}"
    payload = classic_card_payload(
        title,
        section_markdown_blocks(sections, holidays, price_alerts, action_plan),
        "",
    )
    return trim_card_payload(payload)


def element_text(element: dict[str, Any]) -> str:
    tag = element.get("tag")
    if tag == "markdown":
        return str(element.get("content") or "").strip()
    if tag == "div":
        return str(((element.get("text") or {}).get("content") or "")).strip()
    if tag == "note":
        return " ".join(
            str(part.get("content") or "").strip()
            for part in element.get("elements") or []
            if isinstance(part, dict)
        ).strip()
    return ""


def simplified_card_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Same report as div/lark_md, used only if the markdown card is rejected."""
    card = payload.get("card") if isinstance(payload, dict) else None
    if not isinstance(card, dict):
        return plain_text_payload(payload)
    title = ((card.get("header") or {}).get("title") or {}).get("content") or "海外舆情日报"
    elements: list[dict[str, Any]] = []
    for element in card.get("elements") or []:
        if not isinstance(element, dict):
            continue
        tag = element.get("tag")
        if tag == "hr":
            if elements and elements[-1].get("tag") != "hr":
                elements.append({"tag": "hr"})
            continue
        content = tight_markdown(element_text(element))
        if not content:
            continue
        if elements and elements[-1].get("tag") != "hr":
            elements.append({"tag": "hr"})
        elements.append(lark_div(content))
    if elements and elements[-1].get("tag") == "hr":
        elements.pop()
    if not elements:
        elements.append(lark_div(title))
    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {"template": "blue", "title": {"tag": "plain_text", "content": title[:120]}},
            "elements": elements,
        },
    }


def plain_text_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """The report itself, never a generation-failure banner."""
    if isinstance(payload, dict) and payload.get("msg_type") == "interactive":
        text = render_plain_card(payload)
    else:
        text = ""
    if not text.strip():
        text = "海外舆情日报"
    return {"msg_type": "text", "content": {"text": text[:8000]}}


def card_structure_errors(payload: dict[str, Any]) -> list[str]:
    """Classic custom-bot card rules. A failure here is what produced code 11246."""
    errors: list[str] = []
    if payload.get("msg_type") != "interactive":
        return ["msg_type 不是 interactive"]
    card = payload.get("card")
    if not isinstance(card, dict):
        return ["缺少 card"]
    if card.get("schema"):
        errors.append("自定义机器人不接受 schema 2.0")
    if "body" in card:
        errors.append("元素应放在 card.elements")
    header = card.get("header") if isinstance(card.get("header"), dict) else {}
    title = str(((header.get("title") or {}) if isinstance(header.get("title"), dict) else {}).get("content") or "").strip()
    if not title:
        errors.append("标题为空")
    if header.get("template") not in {"blue", "wathet", "turquoise", "green", "yellow", "orange", "red", "carmine", "violet", "purple", "indigo", "grey"}:
        errors.append("header template 无效")
    elements = card.get("elements")
    if not isinstance(elements, list) or not elements:
        errors.append("elements 为空")
    else:
        for element in elements:
            if not isinstance(element, dict):
                errors.append("组件不是对象")
                continue
            tag = element.get("tag")
            if tag not in {"markdown", "div", "hr", "note"}:
                errors.append(f"不支持的组件 {tag}")
                continue
            if tag == "markdown":
                if not str(element.get("content") or "").strip():
                    errors.append("markdown 内容为空")
                if "\n\n" in str(element.get("content") or ""):
                    errors.append("栏目内有空行")
            elif tag == "div":
                text = element.get("text") if isinstance(element.get("text"), dict) else {}
                if text.get("tag") != "lark_md" or not str(text.get("content") or "").strip():
                    errors.append("div 缺少 lark_md 内容")
            elif tag == "note":
                parts = element.get("elements") if isinstance(element.get("elements"), list) else []
                if not parts or not str((parts[0] or {}).get("content") or "").strip():
                    errors.append("note 内容为空")
    if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > 30000:
        errors.append("卡片超过 30KB")
    return errors


def trim_card_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Stay under Feishu's interactive-card size limit by dropping the last news lines."""
    def size() -> int:
        return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    elements = payload["card"]["elements"]
    while size() > FEISHU_CARD_BYTE_LIMIT:
        blocks = [el for el in elements if el.get("tag") in {"markdown", "div"}]
        if not blocks:
            break
        content = element_text(blocks[-1])
        lines = content.split("\n")
        if len(lines) <= 2:
            elements.remove(blocks[-1])
            continue
        trimmed = "\n".join(lines[:-1])
        if blocks[-1].get("tag") == "markdown":
            blocks[-1]["content"] = trimmed
        else:
            blocks[-1]["text"]["content"] = trimmed
    return payload


def render_plain_card(payload: dict[str, Any]) -> str:
    if payload.get("msg_type") == "text":
        return str((payload.get("content") or {}).get("text") or "")
    card = payload["card"]
    lines = [card["header"]["title"]["content"], ""]
    for element in card["elements"]:
        tag = element.get("tag")
        if tag == "hr":
            lines.extend(["", "---", ""])
        elif tag in {"div", "markdown"}:
            lines.append(element_text(element))
        elif tag == "note":
            note = " ".join(
                part.get("content", "")
                for part in element.get("elements", [])
                if isinstance(part, dict)
            ).strip()
            if note:
                lines.extend(["", note])
    return "\n".join(lines).strip() + "\n"


def build_console_preview(
    report_dt: datetime,
    sections: dict[str, list[NewsItem]],
    holidays: dict[str, list[dict[str, Any]]],
    price_alerts: list[dict[str, Any]],
    diagnostics: list[str],
    action_plan: dict[str, list[str]] | None = None,
    notice: str = "",
) -> str:
    payload = build_card_payload(
        report_dt, sections, holidays, price_alerts, action_plan=action_plan, notice=notice,
    )
    text = render_plain_card(payload)
    if diagnostics:
        text += "\n诊断信息\n" + "\n".join(f"- {line}" for line in diagnostics) + "\n"
    return text


def count_report_items(
    sections: dict[str, list[NewsItem]],
    holidays: dict[str, list[dict[str, Any]]],
    price_alerts: list[dict[str, Any]],
) -> int:
    news_count = sum(
        len(sections.get(section, []))
        for section in REPORT_SECTION_ORDER
        if section not in {"holiday_events", "ops_suggestions"}
    )
    holiday_count = sum(len(items) for items in holidays.values())
    return news_count + holiday_count + len(price_alerts)


def validate_report_quality(
    sections: dict[str, list[NewsItem]],
    holidays: dict[str, list[dict[str, Any]]],
    price_alerts: list[dict[str, Any]],
) -> list[str]:
    errors: list[str] = []
    total_items = count_report_items(sections, holidays, price_alerts)
    if total_items == 0:
        errors.append("无合格条目，停止发送，避免硬凑低质量日报")
    if total_items > MAX_REPORT_ITEMS:
        errors.append(f"条目数 {total_items} 超过上限 {MAX_REPORT_ITEMS}")

    for section in REPORT_SECTION_ORDER:
        if section in {"holiday_events", "ops_suggestions"}:
            continue
        if len(sections.get(section, [])) > SECTION_LIMITS.get(section, 3):
            errors.append(f"{SECTION_TITLES[section]} 超过板块上限")
        for item in sections.get(section, []):
            if not item.source_name:
                errors.append(f"缺少信源: {item.title}")
            if len("\n".join(section_item_lines(item, "standard"))) > 700:
                errors.append(f"条目过长: {display_item_title(item)}")
            if section in {"culture_art", "politics", "social_trends"}:
                text = f"{item.title} {item.summary} {item.cn_summary}"
                if not passes_business_gate(section, text, item.business_score):
                    errors.append(f"业务相关性不足: {display_item_title(item)}")
    return errors


def write_audit_files(audit: dict[str, Any]) -> None:
    ensure_data_dir()
    files = {
        "raw_candidates.json": audit.get("raw_candidates", []),
        "filtered_candidates.json": audit.get("filtered_candidates", []),
        "scored_candidates.json": audit.get("scored_candidates", []),
        "final_selected.json": audit.get("final_selected", []),
    }
    if audit.get("llm_selected"):
        files["llm_selected.json"] = audit["llm_selected"]
    if audit.get("quality_errors"):
        files["quality_errors.json"] = audit["quality_errors"]
    for filename, payload in files.items():
        (DATA_DIR / filename).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="海外舆情自动监控并推送到飞书",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--send", action="store_true", help="推送到飞书 webhook")
    mode.add_argument("--dry-run", action="store_true", help="仅输出预览，不推送")
    parser.add_argument("--date", help="报告日期，格式 YYYY-MM-DD")
    parser.add_argument("--timezone", default=DEFAULT_TIMEZONE, help="报告时区")
    parser.add_argument("--webhook", help="飞书 webhook URL；默认读取 FEISHU_WEBHOOK_URL")
    parser.add_argument("--debug", action="store_true", help="输出诊断信息")
    parser.add_argument(
        "--skip-if-already-sent",
        action="store_true",
        help="如果当天已成功推送，则跳过本次发送",
    )
    return parser.parse_args()


def resolve_report_datetime(args: argparse.Namespace) -> datetime:
    try:
        tz = ZoneInfo(args.timezone)
    except ZoneInfoNotFoundError:
        if args.timezone == "Asia/Shanghai":
            tz = timezone(timedelta(hours=8), name="Asia/Shanghai")
        else:
            raise
    if args.date:
        report_date = date.fromisoformat(args.date)
    else:
        now = current_datetime(tz)
        report_date = now.date()
        # A delayed morning slot that starts after midnight, but before 09:20
        # Beijing, still belongs to the previous morning. Do not consume today.
        if os.environ.get("GITHUB_EVENT_NAME") == "schedule":
            cutoff = now.replace(
                hour=DEFAULT_REPORT_HOUR, minute=DEFAULT_REPORT_MINUTE, second=0, microsecond=0,
            )
            if now < cutoff:
                report_date = now.date() - timedelta(days=1)
    return datetime.combine(report_date, datetime.min.time(), tzinfo=tz) + timedelta(
        hours=DEFAULT_REPORT_HOUR,
        minutes=DEFAULT_REPORT_MINUTE,
    )


def archive_report(report_date: date, markdown: str) -> Path:
    path = ARCHIVE_DIR / f"{report_date.year:04d}" / f"{report_date.month:02d}" / f"{report_date.isoformat()}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not markdown.endswith("\n"):
        markdown += "\n"
    path.write_text(markdown, encoding="utf-8")
    return path


NEWS_SECTIONS = (
    "head_releases",
    "music_ai_industry",
    "social_trends",
    "culture_art",
    "politics",
)


def ensure_section_floors(
    sections: dict[str, list[NewsItem]],
    overflow: dict[str, list[NewsItem]],
    pool: dict[str, list[NewsItem]],
    state: dict[str, Any],
    report_dt: datetime,
    diagnostics: list[str],
    health: ReportHealth,
) -> None:
    """Bring each news section toward 3 items using unsent older stories."""
    covered = covered_story_index(state, report_dt.date())
    for section in NEWS_SECTIONS:
        current = list(sections.get(section) or [])
        if len(current) >= 3:
            sections[section] = current[:6]
            continue
        candidates = list(overflow.get(section) or [])
        candidates.extend(pool.get(section) or [])
        if section == "head_releases":
            candidates.extend(overflow.get("music_news") or [])
            candidates.extend(pool.get("music_news") or [])
        seen_links = {item.link for item in current}
        unique: list[NewsItem] = []
        for item in candidates:
            if item.link in seen_links:
                continue
            seen_links.add(item.link)
            unique.append(item)

        used_outlets = {item.source_name for item in current}

        def sort_key(item: NewsItem) -> tuple[int, int, float]:
            age_hours = item_age_in_days(item.published_at, report_dt) * 24
            band = 0 if age_hours <= 48 else 1 if age_hours <= 72 else 2
            same_outlet = 1 if item.source_name in used_outlets else 0
            return (band, same_outlet, -item.score)

        unique.sort(key=sort_key)
        chosen: list[NewsItem] = []
        for item in unique:
            if len(current) + len(chosen) >= 3:
                break
            if story_keys(item) & covered:
                continue
            if any(same_story(item, previous) for previous in current + chosen):
                continue
            chosen.append(item)
        usable: list[NewsItem] = []
        pending = [item for item in chosen if not concise_item_summary(item)]
        ready = [item for item in chosen if concise_item_summary(item)]
        if pending:
            bundle = {section: pending}
            enrich_article_excerpts(bundle, state, diagnostics)
            enrich_cn_summaries(bundle, state, diagnostics)
        for item in ready + pending:
            if concise_item_summary(item):
                usable.append(item)
        if usable:
            current.extend(usable)
            diagnostics.append(
                f"{SECTION_TITLES[section]} 不足 3 条，从更早且未发送的报道补入 {len(usable)} 条"
            )
        sections[section] = current[:6]
        if len(sections[section]) < 3:
            reason = (
                f"{SECTION_TITLES[section]} 只有 {len(sections[section])} 条："
                "放到 7 天内仍没有更多未发送、且能写成中文要点的报道"
            )
            diagnostics.append(reason)
            health.notes.append(reason)


def drop_unverified_translations(sections: dict[str, list[NewsItem]]) -> list[dict[str, str]]:
    dropped: list[dict[str, str]] = []
    for section, items in list(sections.items()):
        kept: list[NewsItem] = []
        for item in items:
            if item.translation_verified:
                kept.append(item)
                continue
            dropped.append(
                {
                    "source": item.source_name,
                    "link": item.link,
                    "reason": item.translation_error or "未确认翻译成功",
                }
            )
        sections[section] = kept
    return dropped


def run_report(args: argparse.Namespace, health: ReportHealth, diagnostics: list[str]) -> int:
    report_dt = resolve_report_datetime(args)
    state = load_state()
    report_date_str = report_dt.date().isoformat()
    if args.send and args.skip_if_already_sent and delivery_already_sent(state, report_date_str):
        health.stage = "skipped"
        health.delivery = "already_sent"
        where = "归档" if archived_report_exists(report_date_str) else "发送记录"
        print(f"{report_date_str} 已有{where}，跳过本次重复发送。")
        return finish_run(health, diagnostics, 0)

    audit: dict[str, Any] = {
        "report_date": report_date_str,
        "raw_candidates": [],
        "filtered_candidates": [],
        "scored_candidates": [],
        "final_selected": [],
    }
    health.stage = "fetching"
    write_run_status(health, diagnostics)
    sections = fetch_section_items(report_dt, diagnostics, audit=audit)
    skipped_stories = dedupe_sections(sections, state, report_dt.date())
    diagnostics.extend(skipped_stories)
    if skipped_stories:
        health.notes.append(f"去重跳过 {len(skipped_stories)} 条")
    feed_failures = [line for line in diagnostics if "抓取失败" in line]
    if feed_failures:
        health.notes.append(f"{len(feed_failures)} 个信源抓取失败")
    holidays = fetch_holiday_items(report_dt.date(), state, diagnostics)
    enrich_article_excerpts(sections, state, diagnostics)
    health.stage = "translation"
    write_run_status(health, diagnostics)
    enrich_cn_summaries(sections, state, diagnostics)
    # Keep an independent copy so partial LLM edits or reclassification cannot
    # leak into a report advertised as a direct translation.
    direct_sections = copy.deepcopy(sections)
    health.stage = "llm"
    write_run_status(health, diagnostics)
    enrich_items_with_llm(sections, state, diagnostics, health)
    price_alerts = fetch_price_alerts(report_dt, state, diagnostics)
    if not health.llm_failures:
        # Keep validated AI news even if the later selection request fails or
        # partially mutates its working copy before failing validation.
        selected_sections = editorial_select_sections(copy.deepcopy(sections), state, diagnostics, audit=audit, health=health)
        if "editorial_selection" not in health.llm_failures:
            sections = selected_sections
        else:
            sections = enforce_report_limits(sections)
            audit.pop("llm_selected", None)

    notice = ""
    if "item_enrichment" in health.llm_failures:
        health.mode = "direct_translation"
        sections = direct_sections
        audit.pop("llm_selected", None)
        notice = direct_translation_notice(health)
    elif health.llm_failures:
        health.mode = "ai_partial"
        stages = "、".join(LLM_STAGE_NAMES.get(stage, stage) for stage in health.llm_failures)
        notice = f"⚠️ 本期新闻已完成 AI 加工；{stages}未完成，已保留可用新闻。详情见本次 Actions。"

    # The quality gate counts holidays and prices too. Reserve their slots before
    # choosing news; otherwise valid per-section limits can still block a report.
    supplementary_count = sum(len(items) for items in holidays.values()) + len(price_alerts)
    if health.mode == "direct_translation":
        dropped = drop_unverified_translations(sections)
        verified_news = any(
            sections.get(section)
            for section in REPORT_SECTION_ORDER
            if section not in {"holiday_events", "ops_suggestions"}
        )
        if dropped and not verified_news:
            health.translation_failures = dropped
        elif dropped:
            health.notes.append(f"已剔除 {len(dropped)} 条基础翻译失败的新闻，其余条目继续发送")
    for section, section_items in list(sections.items()):
        sections[section] = [item for item in section_items if concise_item_summary(item)]
    overflow = {section: list(items) for section, items in sections.items()}
    sections = enforce_report_limits(sections, max_items=max(0, MAX_REPORT_ITEMS - supplementary_count))
    ensure_section_floors(
        sections, overflow, audit.get("backfill_pool") or {}, state, report_dt, diagnostics, health,
    )

    audit["final_selected"] = [
        audit_news_item(item)
        for section in REPORT_SECTION_ORDER
        if section not in {"holiday_events", "ops_suggestions"}
        for item in sections.get(section, [])
    ]
    health.stage = "quality_check"
    quality_errors = validate_report_quality(sections, holidays, price_alerts)
    if quality_errors:
        audit["quality_errors"] = quality_errors
        health.errors.extend(quality_errors)
        diagnostics.extend(f"质量闸门: {error}" for error in quality_errors)
    save_state(state)
    write_audit_files(audit)

    if health.translation_failures:
        health.mode = "failed"
        health.stage = "translation"
        health.errors.append(
            f"LLM 加工失败，且 {len(health.translation_failures)} 条新闻的基础翻译未成功，已停止正式日报。"
        )
        reasons = "；".join(dict.fromkeys(item["reason"] for item in health.translation_failures))
        health.errors.append("基础翻译：" + reasons)
        health.delivery = "not_attempted"
        health.notes.append("生成失败，未向飞书发送任何消息")
        return finish_run(health, diagnostics, 5)

    if quality_errors:
        health.mode = "failed"
        return finish_run(health, diagnostics, 4)

    preview = build_console_preview(
        report_dt=report_dt, sections=sections, holidays=holidays,
        price_alerts=price_alerts, diagnostics=diagnostics if args.debug else [],
        notice=notice,
    )
    payload = build_card_payload(report_dt, sections, holidays, price_alerts, notice=notice)
    (DATA_DIR / "last_report.md").write_text(preview, encoding="utf-8")
    (DATA_DIR / "last_card.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(preview)
    if args.send:
        health.stage = "delivery"
        # Persist before sending: a killed runner can leave the result uncertain.
        health.delivery = "unconfirmed"
        write_run_status(health, diagnostics)
        delivery_code = deliver_payload(payload, args.webhook or os.environ.get("FEISHU_WEBHOOK_URL"), health)
        if delivery_code:
            return finish_run(health, diagnostics, delivery_code)
        record_delivery(state, report_date_str, current_datetime(report_dt.tzinfo).isoformat())
        remember_covered_stories(state, sections, report_dt.date())
        archive_report(report_dt.date(), preview)
        health.notes.append(f"已写入归档 archive/{report_dt.date():%Y/%m}/{report_date_str}.md")
        save_state(state)
    else:
        health.delivery = "preview_only"
    health.stage = "completed"
    return finish_run(health, diagnostics, 0)


def main() -> int:
    args = parse_args()
    if not args.send and not args.dry_run:
        args.dry_run = True
    report_dt = resolve_report_datetime(args)
    health = ReportHealth(report_dt.date().isoformat())
    diagnostics: list[str] = []
    # Local reruns must not display yesterday's report after today's failure.
    ensure_data_dir()
    for filename in ("last_report.md", "last_card.json", "llm_selected.json", "quality_errors.json"):
        (DATA_DIR / filename).unlink(missing_ok=True)
    write_run_status(health, diagnostics)
    try:
        return run_report(args, health, diagnostics)
    except Exception as exc:
        health.mode = "failed"
        health.errors.append(error_reason(exc))
        return finish_run(health, diagnostics, 1)


if __name__ == "__main__":
    sys.exit(main())
