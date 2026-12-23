#!/usr/bin/env python3
"""Build OpenCard Blog (blog.opencard.uk).

Reads:
  content/taxonomy.yml
  content/posts/*.yml
  public/* (styles.css, blog.js, terms.html, privacy.html, 404.html, icon.svg)
  src/worker.js

Writes:
  dist/site/*            (full pre-rendered static site for inspection)
  dist/worker.js         (single Cloudflare Worker ES module with embedded assets)
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import io
import json
import math
import pathlib
import re
import sys
import urllib.parse

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
POSTS_DIR = CONTENT / "posts"
PUBLIC = ROOT / "public"
SRC = ROOT / "src" / "worker.js"
DIST = ROOT / "dist"
SITE_DIR = DIST / "site"
SITE_URL = "https://blog.opencard.uk"
SITE_NAME = "OpenCard Blog"
AUTHOR = "OpenCard"
BUILD_DATE = "2026-12-22"
RSS_ITEM_LIMIT = 50

OG_COLORS = {
    "blue": (47, 91, 255),
    "violet": (124, 92, 255),
    "green": (34, 197, 94),
    "emerald": (16, 185, 129),
    "cyan": (34, 211, 238),
    "amber": (245, 158, 11),
    "rose": (244, 114, 182),
    "indigo": (99, 102, 241),
}

MONTH_KO = ["1월", "2월", "3월", "4월", "5월", "6월", "7월", "8월", "9월", "10월", "11월", "12월"]
MONTH_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
WD_EN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def esc(s: object, quote: bool = True) -> str:
    return html.escape(str(s), quote=quote)


def attr(s: object) -> str:
    return html.escape(str(s), quote=True)


def json_ld(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2).replace("</", "<\\/")


def iso_date(post: dict) -> str:
    return post["date"].isoformat()


def date_ko(post: dict) -> str:
    d = post["date"]
    return f"{d.year}년 {d.month}월 {d.day}일"


def date_en(post: dict) -> str:
    d = post["date"]
    return f"{MONTH_EN[d.month - 1]} {d.day}, {d.year}"


def date_display(post: dict, lang: str) -> str:
    return date_ko(post) if lang == "ko" else date_en(post)


def rfc822(post: dict) -> str:
    d = post["date"]
    return f"{WD_EN[d.weekday()]}, {d.day:02d} {MONTH_EN[d.month - 1]} {d.year} {d.hour:02d}:{d.minute:02d}:{d.second:02d} +0900"


def strip_inline(text: str) -> str:
    s = re.sub(r"`([^`]+)`", r"\1", text)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = s.replace("**", "").replace("__", "")
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def safe_url(url: str) -> str:
    url = url.strip()
    if re.match(r"^(https?://|mailto:)", url, re.I) or url.startswith("/") or url.startswith("#"):
        return url
    return "#"


# ---------------------------------------------------------------------------
# mini Markdown renderer (subset used by the blog)
# ---------------------------------------------------------------------------

def render_inline(text: str) -> str:
    tokens: list[str] = []

    def stash(html_str: str) -> str:
        tokens.append(html_str)
        return f"\x00{len(tokens) - 1}\x00"

    # inline code
    s = re.sub(r"`([^`]+)`", lambda m: stash("<code>" + esc(m.group(1), quote=False) + "</code>"), text)

    def link_repl(m: re.Match) -> str:
        label = m.group(1)
        url = safe_url(m.group(2))
        label_html = format_emphasis(esc(label, quote=False))
        ext = re.match(r"^https?://", url, re.I)
        rel_attr = ' target="_blank" rel="noopener noreferrer"' if ext else ""
        return stash(f'<a href="{attr(url)}"{rel_attr}>{label_html}</a>')

    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link_repl, s)
    s = esc(s, quote=False)
    s = format_emphasis(s)

    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"\x00(\d+)\x00", lambda m: tokens[int(m.group(1))], s)
    return s


def format_emphasis(s: str) -> str:
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", s)
    return s


def split_table_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def render_markdown(md: str) -> tuple[str, list[dict], str, int]:
    lines = md.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    toc: list[dict] = []
    plain: list[str] = []
    i = 0
    hcount = 0
    n = len(lines)

    def is_block_start(idx: int) -> bool:
        ln = lines[idx]
        if not ln.strip():
            return True
        if ln.startswith("```") or ln.startswith(">") or ln.startswith("#"):
            return True
        if re.match(r"^#{2,4}\s+", ln):
            return True
        if re.match(r"^(-{3,}|\*{3,})\s*$", ln):
            return True
        if re.match(r"^[-*]\s+", ln) or re.match(r"^\d+\.\s+", ln):
            return True
        if ln.strip().startswith("|") and idx + 1 < n and re.match(
            r"^\|\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$", lines[idx + 1].strip()
        ):
            return True
        return False

    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        # fenced code
        if line.startswith("```"):
            lang = line[3:].strip()
            buf = []
            i += 1
            while i < n and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            code = "\n".join(buf)
            lang_cls = f' class="language-{attr(lang)}"' if lang else ""
            out.append(f"<pre><code{lang_cls}>{esc(code, quote=False)}</code></pre>")
            plain.append(code)
            continue

        # headings h2-h4
        m = re.match(r"^(#{2,4})\s+(.+)$", line.strip())
        if m:
            level = len(m.group(1))
            raw = m.group(2).strip()
            hcount += 1
            hid = f"sec-{hcount}"
            out.append(f'<h{level} id="{hid}">{render_inline(raw)}</h{level}>')
            if level in (2, 3):
                toc.append({"level": level, "id": hid, "text": strip_inline(raw)})
            plain.append(strip_inline(raw))
            i += 1
            continue

        # horizontal rule
        if re.match(r"^(-{3,}|\*{3,})\s*$", line.strip()):
            out.append("<hr>")
            i += 1
            continue

        # blockquote
        if line.lstrip().startswith(">"):
            buf = []
            while i < n and lines[i].lstrip().startswith(">"):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            inner_parts = []
            current: list[str] = []
            for bl in buf + [""]:
                if bl.strip():
                    current.append(bl.strip())
                elif current:
                    inner_parts.append(" ".join(current))
                    current = []
            inner = "".join(f"<p>{render_inline(p)}</p>" for p in inner_parts if p)
            out.append(f"<blockquote>{inner}</blockquote>")
            plain.extend(inner_parts)
            continue

        # table
        if line.strip().startswith("|") and i + 1 < n and re.match(
            r"^\|\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$", lines[i + 1].strip()
        ):
            header = split_table_row(line)
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append(split_table_row(lines[i]))
                i += 1
            thead = "".join(f"<th>{render_inline(c)}</th>" for c in header)
            body_rows = []
            for r in rows:
                cells = "".join(f"<td>{render_inline(c)}</td>" for c in r)
                body_rows.append(f"<tr>{cells}</tr>")
                plain.append(" ".join(strip_inline(c) for c in r))
            plain.append(" ".join(strip_inline(c) for c in header))
            out.append(
                '<div class="table-wrap"><table><thead><tr>'
                + thead
                + "</tr></thead><tbody>"
                + "".join(body_rows)
                + "</tbody></table></div>"
            )
            continue

        # unordered list
        if re.match(r"^[-*]\s+", line):
            items = []
            while i < n and re.match(r"^[-*]\s+", lines[i]):
                item = re.sub(r"^[-*]\s+", "", lines[i]).strip()
                items.append(item)
                i += 1
            out.append("<ul>" + "".join(f"<li>{render_inline(it)}</li>" for it in items) + "</ul>")
            plain.extend(strip_inline(it) for it in items)
            continue

        # ordered list
        if re.match(r"^\d+\.\s+", line):
            items = []
            while i < n and re.match(r"^\d+\.\s+", lines[i]):
                item = re.sub(r"^\d+\.\s+", "", lines[i]).strip()
                items.append(item)
                i += 1
            out.append("<ol>" + "".join(f"<li>{render_inline(it)}</li>" for it in items) + "</ol>")
            plain.extend(strip_inline(it) for it in items)
            continue

        # paragraph
        buf = []
        while i < n and lines[i].strip() and not is_block_start(i):
            buf.append(lines[i].strip())
            i += 1
        if buf:
            text = " ".join(buf)
            out.append(f"<p>{render_inline(text)}</p>")
            plain.append(strip_inline(text))

    plain_text = re.sub(r"\s+", " ", " ".join(plain)).strip()
    word_count = len(plain_text.split())
    return "\n".join(out), toc, plain_text, word_count


def reading_time(plain: str, lang: str) -> int:
    if lang == "ko":
        chars = len(re.sub(r"\s+", "", plain))
        return max(1, math.ceil(chars / 450))
    words = len(plain.split())
    return max(1, math.ceil(words / 200))


# ---------------------------------------------------------------------------
# content loading
# ---------------------------------------------------------------------------

def load_taxonomy() -> dict:
    return yaml.safe_load((CONTENT / "taxonomy.yml").read_text(encoding="utf-8"))


def load_posts(taxonomy: dict) -> list[dict]:
    posts: list[dict] = []
    cats = taxonomy["categories"]
    tags = taxonomy["tags"]
    for p in sorted(POSTS_DIR.glob("*.yml")):
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
        slug = raw["slug"]
        if not re.match(r"^[a-z0-9][a-z0-9-]*$", slug):
            raise SystemExit(f"invalid slug in {p.name}: {slug}")
        cat = raw["category"]
        if cat not in cats:
            raise SystemExit(f"{p.name}: unknown category {cat}")
        for t in raw.get("tags", []):
            if t not in tags:
                raise SystemExit(f"{p.name}: unknown tag {t}")
        date = raw["date"]
        if isinstance(date, str):
            date = dt.datetime.fromisoformat(date)
        if date.tzinfo is None:
            date = date.replace(tzinfo=dt.timezone(dt.timedelta(hours=9)))
        post = {
            "slug": slug,
            "date": date,
            "date_iso": date.isoformat(),
            "date_ymd": date.strftime("%Y-%m-%d"),
            "category": cat,
            "tags": raw.get("tags", []),
            "featured": bool(raw.get("featured", False)),
            "accent": raw.get("accent", "blue"),
            "title": raw["title"],
            "summary": {k: re.sub(r"\s+", " ", v).strip() for k, v in raw["summary"].items()},
            "raw_body": raw["body"],
            "rendered": {},
        }
        for lang in ("ko", "en"):
            html_body, toc, plain, wc = render_markdown(raw["body"][lang])
            minutes = reading_time(plain, lang)
            tag_labels = [tags[t][lang] for t in post["tags"]]
            search = " ".join(
                [post["title"][lang], post["summary"][lang], " ".join(tag_labels), plain]
            ).lower()
            search = re.sub(r"\s+", " ", search).strip()
            post["rendered"][lang] = {
                "html": html_body,
                "toc": toc,
                "plain": plain,
                "words": wc,
                "minutes": minutes,
                "search": search,
            }
        posts.append(post)
    posts.sort(key=lambda x: (x["date"], x["slug"]), reverse=True)
    return posts


def tag_usage(posts: list[dict], taxonomy: dict) -> list[str]:
    counts: dict[str, int] = {}
    order: dict[str, int] = {t: i for i, t in enumerate(taxonomy["tags"].keys())}
    for p in posts:
        for t in p["tags"]:
            counts[t] = counts.get(t, 0) + 1
    return sorted(counts.keys(), key=lambda t: (-counts[t], order.get(t, 999)))


def cat_usage(posts: list[dict], taxonomy: dict) -> list[str]:
    used = {p["category"] for p in posts}
    return [c for c in taxonomy["categories"].keys() if c in used]


# ---------------------------------------------------------------------------
# URLs & i18n strings
# ---------------------------------------------------------------------------

def home_path(lang: str) -> str:
    return "/en/" if lang == "en" else "/"


def post_path(slug: str, lang: str) -> str:
    return f"/en/posts/{slug}/" if lang == "en" else f"/posts/{slug}/"


def abs_url(path: str) -> str:
    if path.startswith("http"):
        return path
    return SITE_URL + (path if path.startswith("/") else "/" + path)


def ui(lang: str) -> dict:
    if lang == "ko":
        return {
            "blog_sub": "공식 기술 블로그",
            "nav_posts": "글",
            "nav_dev": "개발자",
            "home": "홈",
            "all_posts": "모든 글",
            "all_posts_sub": "홈서버·클라우드·계정·개방성에 관한 OpenCard의 기록",
            "search_ph": "제목·요약·본문 검색 ( / )",
            "search_aria": "글 검색",
            "search_hint": "키보드 / 키로 바로 검색할 수 있습니다", 
            "home_keywords": "OpenCard, OpenCard Blog, 기술 블로그, 홈서버, i3-4150, Alpine Linux, OpenCard Web Cloud, OpenCard One, OAuth, 오픈소스, 안드로이드 개방성",
            "clear_search": "검색어 지우기",
            "category": "카테고리",
            "tags": "태그",
            "all": "전체",
            "reset": "필터 초기화",
            "empty_title": "조건에 맞는 글이 없습니다",
            "empty_desc": "다른 검색어를 입력하거나 필터를 초기화해 보세요.",
            "empty_btn": "필터 초기화",
            "read_more": "읽기",
            "reading_time": "읽는 시간 {n}분",
            "featured": "추천 글",
            "hero_eyebrow": "OPENCARD BLOG · 공식 기술 블로그",
            "hero_title_a": "OpenCard의 ",
            "hero_title_b": "기술과 운영 기록",
            "hero_lead": "10년 된 i3 홈서버 위에 무료 Alpine 클라우드를 얹고, 서비스마다 흩어져 있던 계정을 하나로 묶기까지. OpenCard를 만들며 배운 것들을 한국어와 영어로 기록합니다.",
            "meta_posts": "글 {n}편",
            "meta_langs": "한국어 · English",
            "meta_rss": "RSS 피드",
            "cta_title": "새 글을 RSS로 받아 보세요",
            "cta_desc": "한국어와 영어 글을 모두 담은 피드를 구독할 수 있습니다.",
            "cta_rss": "RSS 구독",
            "cta_github": "GitHub 저장소",
            "toc": "목차",
            "share": "공유",
            "copy_link": "링크 복사",
            "copy_link_copied": "복사됨!",
            "copy_toast": "링크가 복사되었습니다",
            "copy_fail": "주소창의 링크를 복사해 주세요",
            "native_share": "공유…",
            "tags_label": "태그",
            "prev_post": "이전 글",
            "next_post": "다음 글",
            "back_all": "모든 글 보기",
            "back_to_list": "모든 글 목록",
            "author": "OpenCard",
            "rss_title": "RSS 피드",
            "criteria": "기준",
        }
    return {
        "blog_sub": "Official Tech Blog",
        "nav_posts": "Posts",
        "nav_dev": "Developers",
        "home": "Home",
        "all_posts": "All posts",
        "all_posts_sub": "Notes from OpenCard on home servers, cloud, accounts and openness",
        "search_ph": "Search titles, summaries, content ( / )",
        "search_aria": "Search posts",
        "search_hint": "Press / to jump to search",
        "home_keywords": "OpenCard, OpenCard Blog, tech blog, home server, i3-4150, Alpine Linux, OpenCard Web Cloud, OpenCard One, OAuth, open source, Android openness",
        "clear_search": "Clear search",
        "category": "Category",
        "tags": "Tags",
        "all": "All",
        "reset": "Clear filters",
        "empty_title": "No posts match your filters",
        "empty_desc": "Try a different search term or clear the filters.",
        "empty_btn": "Clear filters",
        "read_more": "Read",
        "reading_time": "{n} min read",
        "featured": "Featured",
        "hero_eyebrow": "OPENCARD BLOG · OFFICIAL TECH BLOG",
        "hero_title_a": "Notes on ",
        "hero_title_b": "engineering & operations",
        "hero_lead": "From a ten-year-old i3 home server running free Alpine containers to a single account across every OpenCard service — what we learned building OpenCard, in Korean and English.",
        "meta_posts": "{n} posts",
        "meta_langs": "한국어 · English",
        "meta_rss": "RSS feed",
        "cta_title": "Follow new posts by RSS",
        "cta_desc": "Subscribe to a feed that includes both Korean and English posts.",
        "cta_rss": "Subscribe via RSS",
        "cta_github": "GitHub repository",
        "toc": "On this page",
        "share": "Share",
        "copy_link": "Copy link",
        "copy_link_copied": "Copied!",
        "copy_toast": "Link copied to clipboard",
        "copy_fail": "Please copy the link from the address bar",
        "native_share": "Share…",
        "tags_label": "Tags",
        "prev_post": "Previous",
        "next_post": "Next",
        "back_all": "View all posts",
        "back_to_list": "All posts",
        "author": "OpenCard",
        "rss_title": "RSS feed",
        "criteria": "Posted",
    }


LEGAL_FOOTER_KO = ["이용약관", "개인정보처리방침"]
LEGAL_FOOTER_EN = ["Terms of Service", "Privacy Policy"]

# ---------------------------------------------------------------------------
# shared HTML chunks
# ---------------------------------------------------------------------------

BRAND_MARK_SVG = (
    '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M2 12h4l2.5-6 5 12 2.5-6h6"/></svg>'
)
CLOCK_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>'
)
LINK_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M10 13a5 5 0 0 0 7.1 0l2-2a5 5 0 0 0-7.1-7.1l-1.1 1.1"/>'
    '<path d="M14 11a5 5 0 0 0-7.1 0l-2 2A5 5 0 0 0 12 20l1.1-1.1"/></svg>'
)
X_SVG = (
    '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
    '<path d="M4 4l7.2 9.3L4.6 20H7l5.2-5.5L16.8 20H20l-7.5-9.7L19.4 4H17l-4.8 5.1L8.2 4H4z"/></svg>'
)
FB_SVG = (
    '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
    '<path d="M14 8.5h2.5V5.5H14c-2.2 0-4 1.8-4 4v1.5H7.5v3H10v6.5h3V14h2.3l.7-3H13v-1.5c0-.6.4-1 1-1z"/></svg>'
)
SHARE_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/>'
    '<path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/></svg>'
)
SEARCH_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.6-3.6"/></svg>'
)


def header_html(lang: str, ko_href: str, en_href: str, home_href: str) -> str:
    t = ui(lang)
    ko_cur = ' aria-current="true"' if lang == "ko" else ""
    en_cur = ' aria-current="true"' if lang == "en" else ""
    post_link = home_href + "#posts"
    return f"""<header class="topbar">
  <div class="wrap topbar-inner">
    <a class="brand" href="{attr(home_href)}" aria-label="OpenCard Blog">
      <span class="brand-mark" aria-hidden="true">{BRAND_MARK_SVG}</span>
      <span class="brand-text">
        <strong>OpenCard <em>Blog</em></strong>
        <span class="brand-sub">{esc(t["blog_sub"])}</span>
      </span>
    </a>
    <nav class="topnav" aria-label="Main">
      <a class="topnav-link" href="{attr(post_link)}">{esc(t["nav_posts"])}</a>
      <a class="topnav-link hide-sm" href="https://www.opencard.uk" target="_blank" rel="noopener">OpenCard ↗</a>
      <a class="topnav-link hide-sm" href="https://developers.opencard.uk" target="_blank" rel="noopener">{esc(t["nav_dev"])}</a>
      <div class="lang-switch" role="group" aria-label="Language / 언어">
        <a href="{attr(ko_href)}" data-lang="ko"{ko_cur}>KO</a>
        <a href="{attr(en_href)}" data-lang="en"{en_cur}>EN</a>
      </div>
    </nav>
  </div>
</header>"""


def footer_html(lang: str) -> str:
    if lang == "ko":
        desc = "OpenCard 공식 기술 블로그 — 홈서버, 무료 Alpine 컨테이너 클라우드, 통합 계정, 오픈소스와 개방성 이야기."
        col_blog = "블로그"
        col_oc = "OpenCard"
        col_legal = "고지 및 후원"
        links_blog = [
            ("홈", home_path("ko")),
            ("모든 글", home_path("ko") + "#posts"),
            ("RSS 피드", "/rss.xml"),
            ("GitHub 저장소", "https://github.com/opencard-memory/opencard-blog"),
        ]
        links_legal = [
            ("이용약관", "/terms"),
            ("개인정보처리방침", "/privacy"),
            ("오픈소스 라이선스 (MIT)", "https://github.com/opencard-memory/opencard-blog/blob/main/LICENSE"),
            ("Buy a Server Coffee ☕", "https://buymeacoffee.com/opencard"),
        ]
        bottom_links = [("이용약관", "/terms"), ("개인정보처리방침", "/privacy"), ("RSS", "/rss.xml")]
        bottom_text = "© 2026 OpenCard · blog.opencard.uk"
    else:
        desc = "The official OpenCard technical blog — home servers, free Alpine container cloud, unified accounts, open source and openness."
        col_blog = "Blog"
        col_oc = "OpenCard"
        col_legal = "Legal & Support"
        links_blog = [
            ("Home", home_path("en")),
            ("All posts", home_path("en") + "#posts"),
            ("RSS feed", "/en/rss.xml"),
            ("GitHub repository", "https://github.com/opencard-memory/opencard-blog"),
        ]
        links_legal = [
            ("Terms of Service", "/terms"),
            ("Privacy Policy", "/privacy"),
            ("Open-source license (MIT)", "https://github.com/opencard-memory/opencard-blog/blob/main/LICENSE"),
            ("Buy a Server Coffee ☕", "https://buymeacoffee.com/opencard"),
        ]
        bottom_links = [("Terms", "/terms"), ("Privacy", "/privacy"), ("RSS", "/en/rss.xml")]
        bottom_text = "© 2026 OpenCard · blog.opencard.uk"
    links_oc = [
        ("OpenCard 홈페이지" if lang == "ko" else "OpenCard Home", "https://www.opencard.uk"),
        ("OpenCard Web Cloud", "https://cloud.opencard.uk"),
        ("OpenCard One", "https://account.opencard.uk"),
        ("OpenCard Status", "https://status.opencard.uk"),
        ("OpenCard Developers", "https://developers.opencard.uk"),
    ]

    def lis(links: list[tuple[str, str]], external_ok: bool = False) -> str:
        parts = []
        for label, href in links:
            if href.startswith("http"):
                parts.append(
                    f'<li><a href="{attr(href)}" target="_blank" rel="noopener">{esc(label)}</a></li>'
                )
            else:
                parts.append(f'<li><a href="{attr(href)}">{esc(label)}</a></li>')
        return "".join(parts)

    return f"""<footer class="site-footer">
  <div class="wrap">
    <div class="footer-grid">
      <div class="footer-brand">
        <a class="brand" href="{attr(home_path(lang))}" aria-label="OpenCard Blog">
          <span class="brand-mark" aria-hidden="true">{BRAND_MARK_SVG}</span>
          <span class="brand-text">
            <strong>OpenCard <em>Blog</em></strong>
            <span class="brand-sub">{esc(ui(lang)["blog_sub"])}</span>
          </span>
        </a>
        <p>{esc(desc)}</p>
      </div>
      <div class="footer-col">
        <h3>{esc(col_blog)}</h3>
        <ul>{lis(links_blog)}</ul>
      </div>
      <div class="footer-col">
        <h3>{esc(col_oc)}</h3>
        <ul>{lis(links_oc)}</ul>
      </div>
      <div class="footer-col">
        <h3>{esc(col_legal)}</h3>
        <ul>{lis(links_legal)}</ul>
      </div>
    </div>
    <div class="footer-bottom">
      <span>{esc(bottom_text)}</span>
      <nav aria-label="Footer legal">
        {''.join(f'<a href="{attr(h)}">{esc(l)}</a>' for l, h in bottom_links)}
      </nav>
    </div>
  </div>
</footer>"""


def head_common(lang: str, title: str, desc: str, canonical: str, alternates: list[tuple[str, str]],
                og_type: str, og_title: str, og_desc: str, og_image: str, og_image_alt: str,
                extra_meta: str = "", jsonld: str = "", body_class: str = "") -> str:
    alt_links = "\n".join(
        f'<link rel="alternate" hreflang="{attr(h)}" href="{attr(abs_url(u))}">' for h, u in alternates
    )
    locale = "ko_KR" if lang == "ko" else "en_US"
    locale_alt = "en_US" if lang == "ko" else "ko_KR"
    return f"""<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{esc(title)}</title>
<meta name="description" content="{attr(desc)}">
<meta name="theme-color" content="#060a13">
<meta name="robots" content="index, follow, max-image-preview:large">
<link rel="canonical" href="{attr(abs_url(canonical))}">
{alt_links}
<link rel="alternate" type="application/rss+xml" title="OpenCard Blog RSS" href="/rss.xml">
<link rel="alternate" type="application/rss+xml" title="OpenCard Blog RSS (English)" href="/en/rss.xml">
<meta property="og:type" content="{attr(og_type)}">
<meta property="og:site_name" content="OpenCard Blog">
<meta property="og:title" content="{attr(og_title)}">
<meta property="og:description" content="{attr(og_desc)}">
<meta property="og:url" content="{attr(abs_url(canonical))}">
<meta property="og:locale" content="{locale}">
<meta property="og:locale:alternate" content="{locale_alt}">
<meta property="og:image" content="{attr(abs_url(og_image))}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{attr(og_image_alt)}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{attr(og_title)}">
<meta name="twitter:description" content="{attr(og_desc)}">
<meta name="twitter:image" content="{attr(abs_url(og_image))}">
<meta name="twitter:image:alt" content="{attr(og_image_alt)}">
{extra_meta}
<link rel="icon" type="image/svg+xml" href="/icon.svg">
<link rel="stylesheet" href="/styles.css">
<script src="/blog.js" defer></script>
<script type="application/ld+json">
{jsonld}
</script>"""


# ---------------------------------------------------------------------------
# page builders
# ---------------------------------------------------------------------------

def build_home_html(lang: str, posts: list[dict], taxonomy: dict, build_ver: str) -> str:
    t = ui(lang)
    other = "en" if lang == "ko" else "ko"
    home_url = home_path(lang)
    canonical = home_url
    alternates = [("ko", "/"), ("en", "/en/"), ("x-default", "/")]
    og_image = f"/og/home-{lang}.jpg"
    if lang == "ko":
        title = "OpenCard Blog — 공식 기술 블로그"
        desc = "OpenCard 공식 기술 블로그. 4세대 i3 홈서버, 무료 Alpine Linux 컨테이너 클라우드 OpenCard Web Cloud, OpenCard One 통합 계정, 오픈소스와 안드로이드 개방성 이야기를 한국어와 영어로 전합니다."
    else:
        title = "OpenCard Blog — Official Tech Blog"
        desc = "The official OpenCard technical blog: a 4th-gen i3 home server, OpenCard Web Cloud free Alpine Linux containers, OpenCard One unified accounts, open source and Android openness — in Korean and English."

    jsonld_obj = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebSite",
                "@id": SITE_URL + "/#website",
                "url": SITE_URL + "/",
                "name": SITE_NAME,
                "inLanguage": ["ko", "en"],
                "publisher": {"@id": SITE_URL + "/#publisher"},
            },
            {
                "@type": "Organization",
                "@id": SITE_URL + "/#publisher",
                "name": "OpenCard",
                "url": "https://www.opencard.uk/",
                "logo": {"@type": "ImageObject", "url": SITE_URL + "/icon.svg"},
            },
            {
                "@type": "Blog",
                "@id": SITE_URL + "/#blog",
                "name": SITE_NAME,
                "url": abs_url(home_url),
                "description": desc,
                "inLanguage": lang,
                "publisher": {"@id": SITE_URL + "/#publisher"},
                "blogPost": [
                    {
                        "@type": "BlogPosting",
                        "headline": p["title"][lang],
                        "url": abs_url(post_path(p["slug"], lang)),
                        "datePublished": p["date_iso"],
                        "dateModified": p["date_iso"],
                        "inLanguage": "ko-KR" if lang == "ko" else "en-US",
                    }
                    for p in posts
                ],
            },
        ],
    }

    featured = next((p for p in posts if p.get("featured")), posts[0])
    fcat = taxonomy["categories"][featured["category"]]
    fr = featured["rendered"][lang]

    featured_html = f"""<a class="featured-card" href="{attr(post_path(featured["slug"], lang))}" aria-label="{attr(featured["title"][lang])}">
      <span class="featured-label">★ {esc(t["featured"])}</span>
      <div class="card-top">
        <span class="cat-badge" style="--cat:{attr(fcat['color'])}"><span class="dot"></span>{esc(fcat[lang])}</span>
        <time class="card-date" datetime="{attr(featured['date_iso'])}">{esc(date_display(featured, lang))}</time>
      </div>
      <h2>{esc(featured["title"][lang])}</h2>
      <p>{esc(featured["summary"][lang])}</p>
      <div class="featured-foot">
        <span class="meta-line"><span class="reading-time">{CLOCK_SVG}{esc(t["reading_time"].format(n=fr["minutes"]))}</span></span>
        <span class="read-more">{esc(t["read_more"])} →</span>
      </div>
    </a>"""

    # category chips
    cat_chips = [
        f'<button type="button" class="chip" data-cat="" aria-pressed="true">{esc(t["all"])}</button>'
    ]
    for c in cat_usage(posts, taxonomy):
        cinfo = taxonomy["categories"][c]
        cat_chips.append(
            f'<button type="button" class="chip" data-cat="{attr(c)}" style="--cat:{attr(cinfo["color"])}" aria-pressed="false">'
            f'<span class="dot"></span>{esc(cinfo[lang])}</button>'
        )

    # tag chips
    tag_chips = []
    for tg in tag_usage(posts, taxonomy):
        label = taxonomy["tags"][tg][lang]
        tag_chips.append(
            f'<button type="button" class="chip" data-tag="{attr(tg)}" aria-pressed="false">'
            f'<span class="tag-hash">#</span>{esc(label)}</button>'
        )

    # post cards
    cards = []
    for p in posts:
        cat = taxonomy["categories"][p["category"]]
        r = p["rendered"][lang]
        tags_html = "".join(
            f'<a class="tag-link" href="{attr(home_url)}?tag={attr(tg)}" data-card-tag="{attr(tg)}">#{esc(taxonomy["tags"][tg][lang])}</a>'
            for tg in p["tags"]
        )
        tags_attr = "|".join(p["tags"])
        cards.append(
            f"""<article class="post-card" data-slug="{attr(p['slug'])}" data-category="{attr(p['category'])}" data-tags="{attr(tags_attr)}" data-search="{attr(r['search'])}" style="--cat:{attr(cat['color'])}">
      <div class="card-top">
        <span class="cat-badge" style="--cat:{attr(cat['color'])}"><span class="dot"></span>{esc(cat[lang])}</span>
        <time class="card-date" datetime="{attr(p['date_iso'])}">{esc(date_display(p, lang))}</time>
      </div>
      <h3><a href="{attr(post_path(p['slug'], lang))}">{esc(p['title'][lang])}</a></h3>
      <p class="card-summary">{esc(p['summary'][lang])}</p>
      <div class="card-tags">{tags_html}</div>
      <div class="card-foot">
        <span class="reading-time">{CLOCK_SVG}{esc(t['reading_time'].format(n=r['minutes']))}</span>
        <a class="read-more" href="{attr(post_path(p['slug'], lang))}">{esc(t['read_more'])} →</a>
      </div>
    </article>"""
        )

    head = head_common(
        lang=lang,
        title=title,
        desc=desc,
        canonical=canonical,
        alternates=alternates,
        og_type="website",
        og_title=title,
        og_desc=desc,
        og_image=og_image,
        og_image_alt=title,
        extra_meta=f'<meta name="keywords" content="{attr(t["home_keywords"])}">',
        jsonld=json_ld(jsonld_obj),
    )
    ko_href = "/?lang=ko"
    en_href = "/en/?lang=en"
    header = header_html(lang, ko_href, en_href, home_url)
    footer = footer_html(lang)

    return f"""<!doctype html>
<html lang="{lang}" data-lang="{lang}" data-page="home" data-alt-url="{attr(home_path(other))}">
<head>
{head}
</head>
<body data-page="home">
<a class="skip-link" href="#main">본문으로 건너뛰기</a>
{header}
<main id="main">
  <div class="wrap">
    <section class="hero" aria-labelledby="heroTitle">
      <div class="hero-copy">
        <p class="eyebrow">{esc(t['hero_eyebrow'])}</p>
        <h1 id="heroTitle">{esc(t['hero_title_a'])}<span class="grad">{esc(t['hero_title_b'])}</span></h1>
        <p class="hero-lead">{esc(t['hero_lead'])}</p>
        <ul class="hero-meta">
          <li><b>{esc(t['meta_posts'].format(n=len(posts)))}</b></li>
          <li>{esc(t['meta_langs'])}</li>
          <li><a href="/rss.xml">{esc(t['meta_rss'])}</a></li>
        </ul>
      </div>
      {featured_html}
    </section>

    <section class="section" id="posts" aria-labelledby="postsTitle">
      <div class="section-head">
        <div>
          <h2 id="postsTitle">{esc(t['all_posts'])}</h2>
          <p>{esc(t['all_posts_sub'])}</p>
        </div>
        <span class="result-count" id="resultCount" aria-live="polite">{esc(t['meta_posts'].format(n=len(posts)))}</span>
      </div>

      <div class="toolbar">
        <div class="search-wrap" role="search">
          {SEARCH_SVG}
          <input class="search-input" id="searchInput" type="search" placeholder="{attr(t['search_ph'])}" aria-label="{attr(t['search_aria'])}" autocomplete="off" spellcheck="false">
          <button class="search-clear hidden" id="clearSearch" type="button" aria-label="{attr(t['clear_search'])}">×</button>
        </div>
        <div class="filter-group">
          <span class="filter-label">{esc(t['category'])}</span>
          <div class="chip-row" id="categoryChips" role="group" aria-label="{attr(t['category'])}">
            {''.join(cat_chips)}
          </div>
        </div>
        <div class="filter-group">
          <span class="filter-label">{esc(t['tags'])}</span>
          <div class="chip-row" id="tagChips" role="group" aria-label="{attr(t['tags'])}">
            {''.join(tag_chips)}
          </div>
        </div>
        <div class="toolbar-foot">
          <span class="result-count">{esc(t['search_hint'])}</span>
          <button class="reset-btn hidden" id="resetFilters" type="button" hidden>✕ {esc(t['reset'])}</button>
        </div>
      </div>

      <div class="empty-state hidden" id="emptyState">
        <div class="emoji">🔍</div>
        <h3>{esc(t['empty_title'])}</h3>
        <p>{esc(t['empty_desc'])}</p>
        <button class="btn primary" id="emptyReset" type="button">{esc(t['empty_btn'])}</button>
      </div>

      <div class="grid" id="postGrid">
        {''.join(cards)}
      </div>
    </section>

    <section class="cta-strip" aria-label="RSS and GitHub">
      <div>
        <h3>{esc(t['cta_title'])}</h3>
        <p>{esc(t['cta_desc'])}</p>
      </div>
      <div class="cta-actions">
        <a class="btn primary" href="/{'en/' if lang == 'en' else ''}rss.xml">RSS</a>
        <a class="btn" href="https://github.com/opencard-memory/opencard-blog" target="_blank" rel="noopener">GitHub ↗</a>
      </div>
    </section>
  </div>
</main>
{footer}
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script src="/maint.js" defer></script>
</body>
</html>
"""


def build_post_html(post: dict, lang: str, posts: list[dict], taxonomy: dict) -> str:
    t = ui(lang)
    other = "en" if lang == "ko" else "ko"
    cat = taxonomy["categories"][post["category"]]
    r = post["rendered"][lang]
    path = post_path(post["slug"], lang)
    alt_path = post_path(post["slug"], other)
    canonical = path
    alternates = [
        ("ko", post_path(post["slug"], "ko")),
        ("en", post_path(post["slug"], "en")),
        ("x-default", post_path(post["slug"], "ko")),
    ]
    title_full = f"{post['title'][lang]} · OpenCard Blog"
    desc = post["summary"][lang]
    og_image = f"/og/{lang}/{post['slug']}.jpg"

    keywords = ", ".join([post["title"][lang]] + [taxonomy["tags"][tg][lang] for tg in post["tags"]] + ["OpenCard", "OpenCard Blog"])
    extra_meta = "\n".join(
        [
            f'<meta name="keywords" content="{attr(keywords)}">',
            f'<meta property="article:published_time" content="{attr(post["date_iso"])}">',
            f'<meta property="article:modified_time" content="{attr(post["date_iso"])}">',
            f'<meta property="article:section" content="{attr(cat[lang])}">',
        ]
        + [f'<meta property="article:tag" content="{attr(taxonomy["tags"][tg][lang])}">' for tg in post["tags"]]
    )

    jsonld_obj = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "headline": post["title"][lang],
        "description": desc,
        "inLanguage": "ko-KR" if lang == "ko" else "en-US",
        "datePublished": post["date_iso"],
        "dateModified": post["date_iso"],
        "author": {"@type": "Organization", "name": "OpenCard", "url": "https://www.opencard.uk/"},
        "publisher": {
            "@type": "Organization",
            "name": "OpenCard",
            "url": "https://www.opencard.uk/",
            "logo": {"@type": "ImageObject", "url": SITE_URL + "/icon.svg"},
        },
        "mainEntityOfPage": {"@type": "WebPage", "@id": abs_url(path)},
        "url": abs_url(path),
        "image": [{"@type": "ImageObject", "url": abs_url(og_image), "width": 1200, "height": 630}],
        "keywords": ", ".join(taxonomy["tags"][tg][lang] for tg in post["tags"]),
        "articleSection": cat[lang],
        "wordCount": r["words"],
        "timeRequired": f"PT{r['minutes']}M",
        "isPartOf": {"@type": "Blog", "@id": SITE_URL + "/#blog", "name": "OpenCard Blog", "url": SITE_URL + "/"},
        "about": {"@type": "Thing", "name": "OpenCard", "sameAs": "https://www.opencard.uk/"},
    }

    head = head_common(
        lang=lang,
        title=title_full,
        desc=desc,
        canonical=canonical,
        alternates=alternates,
        og_type="article",
        og_title=post["title"][lang],
        og_desc=desc,
        og_image=og_image,
        og_image_alt=post["title"][lang],
        extra_meta=extra_meta,
        jsonld=json_ld(jsonld_obj),
    )

    ko_href = f"{post_path(post['slug'], 'ko')}?lang=ko"
    en_href = f"{post_path(post['slug'], 'en')}?lang=en"
    home_url = home_path(lang)
    header = header_html(lang, ko_href, en_href, home_url)
    footer = footer_html(lang)

    # TOC
    if r["toc"]:
        toc_items = "".join(
            f'<li class="toc-l{item["level"]}"><a class="toc-link" href="#{attr(item["id"])}">{esc(item["text"])}</a></li>'
            for item in r["toc"]
        )
    else:
        toc_items = f'<li class="toc-empty">{esc("목차가 없습니다" if lang == "ko" else "No sections")}</li>'

    share_url = abs_url(path)
    enc_url = urllib.parse.quote(share_url, safe="")
    enc_title = urllib.parse.quote(post["title"][lang], safe="")
    x_href = f"https://twitter.com/intent/tweet?text={enc_title}&url={enc_url}"
    fb_href = f"https://www.facebook.com/sharer/sharer.php?u={enc_url}"

    share_buttons_header = f"""<div class="share-row">
        <span class="share-label">{esc(t['share'])}</span>
        <button class="share-btn js-copy-link" type="button" data-copied-toast="{attr(t['copy_toast'])}" data-copied-label="{attr(t['copy_link_copied'])}" data-copy-fail-toast="{attr(t['copy_fail'])}">{LINK_SVG}<span class="js-copy-label">{esc(t['copy_link'])}</span></button>
        <a class="share-btn" data-share-net="x" data-share-title="{attr(post['title'][lang])}" href="{attr(x_href)}" target="_blank" rel="noopener">{X_SVG}<span>X</span></a>
        <a class="share-btn" data-share-net="facebook" href="{attr(fb_href)}" target="_blank" rel="noopener">{FB_SVG}<span>Facebook</span></a>
        <button class="share-btn js-native-share hidden" type="button">{SHARE_SVG}<span>{esc(t['native_share'])}</span></button>
      </div>"""

    aside_share_buttons = f"""<div class="aside-share">
        <button class="share-btn js-copy-link" type="button" data-copied-toast="{attr(t['copy_toast'])}" data-copied-label="{attr(t['copy_link_copied'])}" data-copy-fail-toast="{attr(t['copy_fail'])}">{LINK_SVG}<span class="js-copy-label">{esc(t['copy_link'])}</span></button>
        <a class="share-btn" data-share-net="x" data-share-title="{attr(post['title'][lang])}" href="{attr(x_href)}" target="_blank" rel="noopener">{X_SVG}<span>X</span></a>
        <a class="share-btn" data-share-net="facebook" href="{attr(fb_href)}" target="_blank" rel="noopener">{FB_SVG}<span>Facebook</span></a>
      </div>"""

    # prev / next by chronological order
    idx = posts.index(post)
    newer = posts[idx - 1] if idx - 1 >= 0 else None
    older = posts[idx + 1] if idx + 1 < len(posts) else None

    def nav_card(p: dict | None, direction: str) -> str:
        if p is None:
            return '<a class="empty" href="#" aria-hidden="true" tabindex="-1"><span class="dir">&nbsp;</span><span class="title">&nbsp;</span></a>'
        label = t["prev_post"] if direction == "prev" else t["next_post"]
        cls = "prev" if direction == "prev" else "next"
        return (
            f'<a class="{cls}" href="{attr(post_path(p["slug"], lang))}">'
            f'<span class="dir">{esc(label)}</span>'
            f'<span class="title">{esc(p["title"][lang])}</span></a>'
        )

    article_tags = "".join(
        f'<a href="{attr(home_url)}?tag={attr(tg)}">#{esc(taxonomy["tags"][tg][lang])}</a>' for tg in post["tags"]
    )

    body_content = f"""{r['html']}
      <div class="article-tags">
        <span class="label">{esc(t['tags_label'])}</span>
        {article_tags}
      </div>
      <nav class="post-nav" aria-label="Post navigation">
        {nav_card(older, 'prev')}
        {nav_card(newer, 'next')}
      </nav>"""

    crumbs = (
        f'<a href="{attr(home_url)}">{esc(t["home"])}</a>'
        f'<span class="sep">/</span>'
        f'<a href="{attr(home_url)}?category={attr(post["category"])}">{esc(cat[lang])}</a>'
        f'<span class="sep">/</span>'
        f'<span aria-current="page">{esc(post["title"][lang])}</span>'
    )

    return f"""<!doctype html>
<html lang="{lang}" data-lang="{lang}" data-page="post" data-alt-url="{attr(alt_path)}">
<head>
{head}
</head>
<body data-page="post">
<div class="read-progress" id="readProgress" aria-hidden="true"></div>
<a class="skip-link" href="#articleBody">본문으로 건너뛰기</a>
{header}
<main class="article-page wrap" id="main">
  <nav class="crumbs" aria-label="Breadcrumb">{crumbs}</nav>
  <header class="article-head">
    <span class="cat-badge" style="--cat:{attr(cat['color'])}"><span class="dot"></span>{esc(cat[lang])}</span>
    <h1>{esc(post['title'][lang])}</h1>
    <p class="article-summary">{esc(post['summary'][lang])}</p>
    <div class="article-meta">
      <span class="item"><time datetime="{attr(post['date_iso'])}">{esc(date_display(post, lang))}</time></span>
      <span class="item reading-time">{CLOCK_SVG}{esc(t['reading_time'].format(n=r['minutes']))}</span>
      <span class="item author">{esc(t['author'])}</span>
    </div>
    {share_buttons_header}
  </header>

  <div class="article-grid">
    <article class="article-body" id="articleBody">
      {body_content}
    </article>

    <aside class="article-aside">
      <div class="aside-card">
        <h2 class="aside-title">{esc(t['toc'])}</h2>
        <nav aria-label="{attr(t['toc'])}">
          <ul class="toc-list">
            {toc_items}
          </ul>
        </nav>
      </div>
      <div class="aside-card aside-share">
        <h2 class="aside-title">{esc(t['share'])}</h2>
        {aside_share_buttons}
      </div>
      <div class="aside-card">
        <h2 class="aside-title">{esc(t['nav_posts'])}</h2>
        <div class="aside-links">
          <a href="{attr(home_url)}#posts"><span>{esc(t['back_all'])}</span><span aria-hidden="true">→</span></a>
          <a href="/{'en/' if lang == 'en' else ''}rss.xml"><span>{esc(t['rss_title'])}</span><span aria-hidden="true">→</span></a>
        </div>
      </div>
    </aside>
  </div>

  <a class="back-link" href="{attr(home_url)}#posts">← {esc(t['back_to_list'])}</a>
</main>
{footer}
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script src="/maint.js" defer></script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# RSS / sitemap / robots
# ---------------------------------------------------------------------------

def cdata(s: str) -> str:
    return "<![CDATA[" + s.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def build_rss(posts: list[dict], taxonomy: dict, lang_filter: str | None, self_path: str) -> str:
    items = []
    for p in posts:
        langs = [lang_filter] if lang_filter else ["ko", "en"]
        for lang in langs:
            r = p["rendered"][lang]
            cat = taxonomy["categories"][p["category"]]
            url = abs_url(post_path(p["slug"], lang))
            tags_xml = "".join(
                f"<category>{esc(taxonomy['tags'][tg][lang], quote=False)}</category>" for tg in p["tags"]
            )
            items.append(
                f"""    <item>
      <title>{esc(p['title'][lang], quote=False)}</title>
      <link>{esc(url, quote=False)}</link>
      <guid isPermaLink="true">{esc(url, quote=False)}</guid>
      <pubDate>{rfc822(p)}</pubDate>
      <dc:creator>{esc(AUTHOR, quote=False)}</dc:creator>
      <dc:language>{lang}</dc:language>
      <category>{esc(cat[lang], quote=False)}</category>
      {tags_xml}
      <description>{esc(p['summary'][lang], quote=False)}</description>
      <content:encoded>{cdata(r['html'])}</content:encoded>
    </item>"""
            )
    # sort by date desc (items appended ko then en per post already sorted)
    channel_lang = lang_filter or "ko"
    if lang_filter == "en":
        title = "OpenCard Blog (English)"
        desc = "OpenCard official technical blog — English posts"
    else:
        title = "OpenCard Blog"
        desc = "OpenCard 공식 기술 블로그 — 한국어·영어 글"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>{esc(title, quote=False)}</title>
    <link>{SITE_URL}/</link>
    <atom:link href="{abs_url(self_path)}" rel="self" type="application/rss+xml"/>
    <description>{esc(desc, quote=False)}</description>
    <language>{channel_lang}</language>
    <lastBuildDate>{rfc822(posts[0])}</lastBuildDate>
    <generator>opencard-blog static builder</generator>
{chr(10).join(items)}
  </channel>
</rss>
"""


def build_sitemap(posts: list[dict]) -> str:
    entries: list[str] = []

    def url_entry(loc: str, lastmod: str, changefreq: str, priority: str, alts: list[tuple[str, str]]) -> str:
        alt_xml = "\n".join(
            f'    <xhtml:link rel="alternate" hreflang="{h}" href="{attr(abs_url(u))}"/>' for h, u in alts
        )
        return f"""  <url>
    <loc>{esc(abs_url(loc), quote=False)}</loc>
    <lastmod>{lastmod}</lastmod>
    <changefreq>{changefreq}</changefreq>
    <priority>{priority}</priority>
{alt_xml}
  </url>"""

    latest = posts[0]["date_ymd"]
    home_alts = [("ko", "/"), ("en", "/en/"), ("x-default", "/")]
    entries.append(url_entry("/", latest, "daily", "1.0", home_alts))
    entries.append(url_entry("/en/", latest, "daily", "0.9", home_alts))
    for p in posts:
        alts = [
            ("ko", post_path(p["slug"], "ko")),
            ("en", post_path(p["slug"], "en")),
            ("x-default", post_path(p["slug"], "ko")),
        ]
        entries.append(url_entry(post_path(p["slug"], "ko"), p["date_ymd"], "monthly", "0.8", alts))
        entries.append(url_entry(post_path(p["slug"], "en"), p["date_ymd"], "monthly", "0.7", alts))
    terms_alts = [("ko", "/terms"), ("en", "/terms?lang=en"), ("x-default", "/terms")]
    priv_alts = [("ko", "/privacy"), ("en", "/privacy?lang=en"), ("x-default", "/privacy")]
    entries.append(url_entry("/terms", latest, "yearly", "0.3", terms_alts))
    entries.append(url_entry("/privacy", latest, "yearly", "0.3", priv_alts))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
        + "\n".join(entries)
        + "\n</urlset>\n"
    )


def build_robots() -> str:
    return f"User-agent: *\nAllow: /\nDisallow: /healthz\n\nSitemap: {SITE_URL}/sitemap.xml\n"


# ---------------------------------------------------------------------------
# OG images (1200×630 JPEG) with Pillow
# ---------------------------------------------------------------------------

FONT_CANDIDATES = [
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def find_font() -> str | None:
    for f in FONT_CANDIDATES:
        if pathlib.Path(f).exists():
            return f
    return None


def wrap_text(draw, text: str, font, max_width: int, max_lines: int) -> list[str]:
    tokens = text.split(" ")
    lines: list[str] = []
    cur = ""
    for tok in tokens:
        cand = tok if not cur else cur + " " + tok
        if draw.textlength(cand, font=font) <= max_width:
            cur = cand
        else:
            if cur:
                lines.append(cur)
                cur = tok
            else:
                cur = tok
            # break a single very long token
            while draw.textlength(cur, font=font) > max_width and len(cur) > 1:
                cut = len(cur) - 1
                while cut > 1 and draw.textlength(cur[:cut], font=font) > max_width:
                    cut -= 1
                lines.append(cur[:cut])
                cur = cur[cut:]
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    return lines


def make_og_image(title: str, category: str, meta: str, accent_rgb: tuple[int, int, int], lang: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    W, H = 1200, 630
    font_path = find_font()
    if not font_path:
        raise SystemExit("No font found for OG image generation")

    # background gradient
    base = Image.new("RGB", (W, H), (7, 12, 23))
    grad = Image.new("RGB", (1, H))
    gd = ImageDraw.Draw(grad)
    top = (8, 15, 31)
    bot = (5, 9, 18)
    for y in range(H):
        t = y / (H - 1)
        gd.point((0, y), fill=tuple(int(top[i] * (1 - t) + bot[i] * t) for i in range(3)))
    base = grad.resize((W, H))

    # accent glows
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(glow)
    ar, ag, ab = accent_rgb
    gdr.ellipse((-180, -220, 540, 360), fill=(ar, ag, ab, 135))
    gdr.ellipse((820, -160, 1420, 320), fill=(139, 92, 246, 105))
    gdr.ellipse((360, 470, 900, 860), fill=(34, 211, 238, 46))
    glow = glow.filter(ImageFilter.GaussianBlur(95))
    base = Image.alpha_composite(base.convert("RGBA"), glow)

    # subtle grid
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd2 = ImageDraw.Draw(grid)
    for x in range(0, W, 56):
        gd2.line([(x, 0), (x, H)], fill=(148, 163, 184, 16), width=1)
    for y in range(0, H, 56):
        gd2.line([(0, y), (W, y)], fill=(148, 163, 184, 16), width=1)
    base = Image.alpha_composite(base, grid)
    img = base.convert("RGB")
    draw = ImageDraw.Draw(img)

    # top brand row
    # logo mark
    mark_x, mark_y, mark_s = 64, 54, 46
    for yy in range(mark_s):
        for xx in range(mark_s):
            t = (xx + yy) / (2 * mark_s)
            col = (
                int(47 * (1 - t) + 124 * t),
                int(91 * (1 - t) + 92 * t),
                int(255 * (1 - t) + 255 * t),
            )
            # rounded corner mask
            rx = min(xx, mark_s - 1 - xx)
            ry = min(yy, mark_s - 1 - yy)
            if rx < 12 and ry < 12 and (12 - rx) ** 2 + (12 - ry) ** 2 > 12 ** 2:
                continue
            draw.point((mark_x + xx, mark_y + yy), fill=col)
    # wave path
    pts = [
        (mark_x + 10, mark_y + 24),
        (mark_x + 17, mark_y + 24),
        (mark_x + 21, mark_y + 14),
        (mark_x + 27, mark_y + 34),
        (mark_x + 31, mark_y + 22),
        (mark_x + 36, mark_y + 24),
    ]
    draw.line(pts, fill=(255, 255, 255), width=3, joint="curve")

    f_brand = ImageFont.truetype(font_path, 27)
    draw.text((mark_x + 60, mark_y + 8), "OpenCard Blog", font=f_brand, fill=(233, 239, 252), stroke_width=1, stroke_fill=(233, 239, 252))
    f_url = ImageFont.truetype(font_path, 18)
    draw.text((W - 64 - draw.textlength("blog.opencard.uk", font=f_url), mark_y + 14), "blog.opencard.uk", font=f_url, fill=(122, 141, 173))

    # category pill
    f_pill = ImageFont.truetype(font_path, 21)
    pill_text = category
    tw = draw.textlength(pill_text, font=f_pill)
    px, py = 64, 162
    pill_w, pill_h = int(tw + 34), 40
    pill_bg = tuple(min(255, int(c * 0.35 + 12)) for c in accent_rgb)
    draw.rounded_rectangle([px, py, px + pill_w, py + pill_h], radius=20, fill=pill_bg, outline=accent_rgb, width=2)
    draw.text((px + 17, py + 6), pill_text, font=f_pill, fill=(240, 245, 255))

    # title (auto-size)
    max_w = W - 128
    max_lines = 3
    size = 60
    lines: list[str] = []
    while size >= 38:
        f_title = ImageFont.truetype(font_path, size)
        lines = wrap_text(draw, title, f_title, max_w, max_lines)
        total_w_ok = all(draw.textlength(l, font=f_title) <= max_w for l in lines)
        joined_fits = " ".join(lines) == title
        if total_w_ok and joined_fits and len(lines) <= max_lines:
            break
        size -= 4
    f_title = ImageFont.truetype(font_path, size)
    y = 224
    line_h = int(size * 1.28)
    for ln in lines:
        draw.text((64, y), ln, font=f_title, fill=(238, 243, 253), stroke_width=1, stroke_fill=(238, 243, 253))
        y += line_h

    # accent underline
    line_y = min(H - 120, max(y + 10, 470))
    draw.rounded_rectangle([64, line_y, 150, line_y + 5], radius=3, fill=accent_rgb)
    draw.rounded_rectangle([156, line_y, 198, line_y + 5], radius=3, fill=(139, 92, 246))
    draw.rounded_rectangle([204, line_y, 232, line_y + 5], radius=3, fill=(34, 211, 238))

    # bottom meta
    f_meta = ImageFont.truetype(font_path, 22)
    draw.text((64, H - 68), meta, font=f_meta, fill=(154, 169, 196))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=82, optimize=True, progressive=True)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# build main
# ---------------------------------------------------------------------------

def ensure_clean_dir(p: pathlib.Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def write_site_file(rel: str, content: str | bytes) -> None:
    p = SITE_DIR / rel.lstrip("/")
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        p.write_bytes(content)
    else:
        p.write_text(content, encoding="utf-8")


def build() -> pathlib.Path:
    taxonomy = load_taxonomy()
    posts = load_posts(taxonomy)
    if not posts:
        raise SystemExit("no posts found")

    assets: dict[str, str] = {}
    binary_assets: dict[str, str] = {}  # base64

    # static public files
    for p in sorted(PUBLIC.rglob("*")):
        if p.is_file():
            key = "/" + p.relative_to(PUBLIC).as_posix()
            assets[key] = p.read_text(encoding="utf-8")

    # pages
    for lang in ("ko", "en"):
        home = build_home_html(lang, posts, taxonomy, BUILD_DATE)
        rel = "en/index.html" if lang == "en" else "index.html"
        assets["/" + rel] = home
        write_site_file(rel, home)
        for post in posts:
            page = build_post_html(post, lang, posts, taxonomy)
            rel = ("en/" if lang == "en" else "") + f"posts/{post['slug']}/index.html"
            assets["/" + rel] = page
            write_site_file(rel, page)

    rss_all = build_rss(posts, taxonomy, None, "/rss.xml")
    rss_en = build_rss(posts, taxonomy, "en", "/en/rss.xml")
    sitemap = build_sitemap(posts)
    robots = build_robots()
    assets["/rss.xml"] = rss_all
    assets["/en/rss.xml"] = rss_en
    assets["/sitemap.xml"] = sitemap
    assets["/robots.txt"] = robots
    write_site_file("rss.xml", rss_all)
    write_site_file("en/rss.xml", rss_en)
    write_site_file("sitemap.xml", sitemap)
    write_site_file("robots.txt", robots)

    # OG images
    for lang in ("ko", "en"):
        og = make_og_image(
            title="OpenCard Blog" if lang == "en" else "OpenCard Blog — 기술과 운영 기록",
            category="Official Tech Blog" if lang == "en" else "공식 기술 블로그",
            meta="blog.opencard.uk · Home server · Free Alpine cloud · OpenCard One",
            accent_rgb=OG_COLORS["blue"],
            lang=lang,
        )
        key = f"/og/home-{lang}.jpg"
        binary_assets[key] = base64.b64encode(og).decode("ascii")
        write_site_file(key.lstrip("/"), og)
    for post in posts:
        cat = taxonomy["categories"][post["category"]]
        accent = OG_COLORS.get(post["accent"], OG_COLORS["blue"])
        for lang in ("ko", "en"):
            r = post["rendered"][lang]
            meta_bits = [date_display(post, lang), f"{r['minutes']} min read" if lang == "en" else f"읽는 시간 {r['minutes']}분", "OpenCard Blog"]
            og = make_og_image(
                title=post["title"][lang],
                category=cat[lang],
                meta=" · ".join(meta_bits),
                accent_rgb=accent,
                lang=lang,
            )
            key = f"/og/{lang}/{post['slug']}.jpg"
            binary_assets[key] = base64.b64encode(og).decode("ascii")
            write_site_file(key.lstrip("/"), og)

    # worker bundle
    template = SRC.read_text(encoding="utf-8")
    if "/*__ASSETS__*/" not in template:
        raise SystemExit("src/worker.js missing /*__ASSETS__*/ placeholder")
    injection = (
        "const ASSETS = "
        + json.dumps(assets, ensure_ascii=False).replace("</", "<\\/")
        + ";\nconst BINARY_ASSETS = "
        + json.dumps(binary_assets, ensure_ascii=False)
        + ";"
    )
    worker = template.replace("/*__ASSETS__*/", injection, 1)
    DIST.mkdir(parents=True, exist_ok=True)
    out = DIST / "worker.js"
    out.write_text(worker, encoding="utf-8")

    # verification dump
    meta = {
        "posts": [
            {
                "slug": p["slug"],
                "date": p["date_iso"],
                "category": p["category"],
                "tags": p["tags"],
                "minutes": {l: p["rendered"][l]["minutes"] for l in ("ko", "en")},
                "words": {l: p["rendered"][l]["words"] for l in ("ko", "en")},
                "toc": {l: len(p["rendered"][l]["toc"]) for l in ("ko", "en")},
            }
            for p in posts
        ],
        "assets": sorted(assets.keys()),
        "binary_assets": sorted(binary_assets.keys()),
    }
    (DIST / "build-info.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"built {len(posts)} posts (KO+EN) · {len(assets)} text assets · {len(binary_assets)} images")
    print(f"worker: {out.relative_to(ROOT)} — {out.stat().st_size:,} bytes")
    for p in posts:
        print(
            f"  - {p['slug']}: ko {p['rendered']['ko']['minutes']}m/{p['rendered']['ko']['words']}w, "
            f"en {p['rendered']['en']['minutes']}m/{p['rendered']['en']['words']}w, toc {len(p['rendered']['ko']['toc'])}/{len(p['rendered']['en']['toc'])}"
        )
    return out


if __name__ == "__main__":
    build()
