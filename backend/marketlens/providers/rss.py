"""News headlines from RSS feeds. Only the headline, publisher, time and link are kept:
no article text is fetched or stored, and nothing is summarised or rewritten."""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import UTC
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlparse

from .. import config
from .base import ProviderInfo
from .http import PoliteClient, client

INFO = ProviderInfo(key="rss_news", name="News headlines (Google News, Economic Times, Business Standard RSS)",
                    licence="public RSS feeds; headlines and links only", freshness="delayed", capabilities=["news"])

_TAG = re.compile(r"<[^>]+>")


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", _TAG.sub("", text or "")).strip()


def parse_feed(data: bytes, feed: str) -> list[dict]:
    """RSS 2.0 items -> rows. Items without an https link or a title are dropped."""
    head = data[:2048].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        return []
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    out = []
    for item in root.iter("item"):
        title, link = _clean(item.findtext("title")), (item.findtext("link") or "").strip()
        if not title or urlparse(link).scheme != "https":
            continue
        when = None
        try:
            parsed = parsedate_to_datetime((item.findtext("pubDate") or "").strip())
            when = (parsed.astimezone(UTC) if parsed.tzinfo else parsed).replace(tzinfo=None)
        except (TypeError, ValueError, IndexError):
            when = None
        source = item.find("source")
        publisher = _clean(source.text) if source is not None and source.text else urlparse(link).netloc.removeprefix("www.")
        # Google News appends " - Publisher" to every headline; the publisher is kept in its own column.
        if publisher and title.endswith(" - " + publisher):
            title = title[: -len(publisher) - 3].strip()
        out.append({"id": hashlib.sha256(link.encode()).hexdigest()[:24], "title": title[:400], "link": link,
                    "publisher": publisher[:120], "published_at": when, "feed": feed})
    return out


class RssNews:
    info = INFO

    def __init__(self, http: PoliteClient | None = None):
        self.http = http or client()

    def headlines(self, query: str) -> list[dict]:
        """Google News search feed for a company name (quoted, India edition)."""
        url = config.endpoints()["news"]["google_company"].format(query=quote(f'"{query}"', safe=""))
        body = self.http.get(url)
        return parse_feed(body, "Google News") if body else []

    def feed(self, name: str) -> list[dict]:
        url = config.endpoints()["news"]["feeds"][name]
        body = self.http.get(url)
        return parse_feed(body, name) if body else []
