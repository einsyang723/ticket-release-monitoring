"""tixCraft 票區頁爬蟲實作。

注意:selector 依 tixCraft 票區頁的常見結構(`.area-list li`)假設撰寫,
fixtures 尚未以真實頁面快照驗證,正式上線前需以真實快照校正。
"""

import re

import httpx
from bs4 import BeautifulSoup

from notifier.models import SectionState
from notifier.scraper.base import Scraper

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)

TICKET_URL_PATTERN = re.compile(
    r"^https://(www\.)?tixcraft\.com/(activity/(detail|game)|ticket/(area|game))/[\w\-/]+/?$"
)

_SOLD_OUT_MARKERS = ("已售完", "售完", "sold out")
_SUSPENDED_MARKERS = ("暫停", "suspend")
_AVAILABLE_MARKERS = ("剩餘", "熱賣", "available", "remaining")

# 票區文字內的狀態標記,先移除後再剝掉尾端價格,留下票區名稱
_STATUS_NOISE = re.compile(r"已售完|暫停販售|熱賣中|剩餘\s*\d+|Sold out|Available", re.IGNORECASE)
_TRAILING_PRICE = re.compile(r"\s*[\d,]+\s*$")


def _clean_section_name(text: str) -> str:
    """從票區文字移除狀態標記與尾端價格,取得票區名稱。"""
    name = _STATUS_NOISE.sub("", text)
    return _TRAILING_PRICE.sub("", name).strip()


def is_valid_ticket_url(url: str) -> bool:
    """檢查是否為可接受的 tixCraft 售票頁網址。"""
    return bool(TICKET_URL_PATTERN.match(url))


class TixcraftScraper(Scraper):
    """tixCraft 平台爬蟲:httpx async 抓取 + BeautifulSoup 解析。"""

    def __init__(self, timeout_seconds: float = 15.0, headers: dict[str, str] | None = None):
        self._timeout = timeout_seconds
        self._headers = {"User-Agent": USER_AGENT, **(headers or {})}

    async def fetch(self, url: str) -> str:
        """抓取頁面 HTML;非 2xx 直接 raise httpx.HTTPStatusError。"""
        async with httpx.AsyncClient(
            headers=self._headers, timeout=self._timeout, follow_redirects=True
        ) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.text

    def parse(self, html: str) -> dict[str, SectionState]:
        """解析票區頁 HTML,回傳 {票區名稱: 狀態}。"""
        soup = BeautifulSoup(html, "html.parser")
        result: dict[str, SectionState] = {}
        for li in soup.select(".area-list li"):
            text = li.get_text(" ", strip=True)
            if not text:
                continue
            name = _clean_section_name(text)
            if not name:
                continue
            result[name] = self._classify(text, has_link=li.find("a") is not None)
        return result

    @staticmethod
    def _classify(text: str, has_link: bool) -> SectionState:
        """依票區文字與是否有連結判斷狀態。"""
        lowered = text.lower()
        if any(m in lowered for m in _SOLD_OUT_MARKERS):
            return SectionState.SOLD_OUT
        if any(m in lowered for m in _SUSPENDED_MARKERS):
            return SectionState.SUSPENDED
        if any(m in lowered for m in _AVAILABLE_MARKERS) or has_link:
            return SectionState.AVAILABLE
        return SectionState.UNKNOWN

    def parse_title(self, html: str) -> str | None:
        """從頁面取出場次標題(<title>),取不到時回傳 None。"""
        soup = BeautifulSoup(html, "html.parser")
        if soup.title and soup.title.string:
            return soup.title.string.strip() or None
        return None
