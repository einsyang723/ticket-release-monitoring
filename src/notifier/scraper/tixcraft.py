"""tixCraft 票區頁爬蟲實作。

頁面結構依真實 tixCraft 票區頁(/ticket/area/)校正:
- 票區列表在 `div.zone.area-list` 內,單一 zone 為 `ul.area-list#group_N`,
  多 zone 另有 `div.zone-label[data-id]` 標頭。
- 各票區的購買連結藏在 `<script>` 內的 `areaUrlList = {id: url}`;
  票區 `<a>` 有 id 且能在 areaUrlList 查到 url 才是可購買,不能只看售完字樣。
- tixCraft 部分頁面需要登入 session,支援讀取瀏覽器匯出的
  Netscape 格式 cookies.txt(選配)。
"""

import json
import re
from pathlib import Path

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

# 售完/暫停字樣(參考實戰專案累積的多語 pattern)
_SOLD_OUT_PATTERN = re.compile(
    r"已售完|選購一空|售完|sold out|no tickets|完売|空席なし|暫無", re.IGNORECASE
)
_SUSPENDED_PATTERN = re.compile(r"暫停|suspend", re.IGNORECASE)
_AVAILABLE_PATTERN = re.compile(r"剩餘\s*\d+|熱賣|available|remaining|席残り", re.IGNORECASE)

# `<script>` 內的 areaUrlList = {'a1': '/ticket/ticket/...', ...}
_AREA_URL_LIST_PATTERN = re.compile(r"areaUrlList\s*=\s*(\{.*?\})\s*;", re.DOTALL)

_STATUS_NOISE = re.compile(
    r"已售完|選購一空|暫停販售|熱賣中|剩餘\s*\d+|Sold out|Available", re.IGNORECASE
)
_TRAILING_PRICE = re.compile(r"\s*[\d,]+\s*$")


def is_valid_ticket_url(url: str) -> bool:
    """檢查是否為可接受的 tixCraft 售票頁網址。"""
    return bool(TICKET_URL_PATTERN.match(url))


def load_netscape_cookies(path: str) -> dict[str, str]:
    """解析瀏覽器匯出的 Netscape 格式 cookies.txt,回傳 {name: value}。

    檔案不存在時回傳空 dict;格式不完整的行靜默略過。
    """
    file = Path(path)
    if not file.is_file():
        return {}
    cookies: dict[str, str] = {}
    for line in file.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        fields = line.split("\t")
        if len(fields) >= 7:
            cookies[fields[5]] = fields[6]
    return cookies


def _extract_area_url_list(html: str) -> dict[str, str] | None:
    """取出 script 內的 areaUrlList 對照表;頁面沒有此變數時回傳 None。"""
    m = _AREA_URL_LIST_PATTERN.search(html)
    if not m:
        return None
    try:
        return json.loads(m.group(1).replace("'", '"'))
    except json.JSONDecodeError:
        return None


def _clean_section_name(text: str) -> str:
    """從票區文字移除狀態標記與尾端價格,取得票區名稱。"""
    name = _STATUS_NOISE.sub("", text)
    return _TRAILING_PRICE.sub("", name).strip()


class TixcraftScraper(Scraper):
    """tixCraft 平台爬蟲:httpx async 抓取 + BeautifulSoup 解析。"""

    def __init__(
        self,
        timeout_seconds: float = 15.0,
        headers: dict[str, str] | None = None,
        cookies_file: str = "",
    ):
        self._timeout = timeout_seconds
        self._headers = {"User-Agent": USER_AGENT, **(headers or {})}
        self._cookies_file = cookies_file

    async def fetch(self, url: str) -> str:
        """抓取頁面 HTML;非 2xx 直接 raise httpx.HTTPStatusError。

        每次讀取 cookies 檔,使用者更新 cookies 後不需重啟服務。
        """
        cookies = load_netscape_cookies(self._cookies_file) if self._cookies_file else {}
        async with httpx.AsyncClient(
            headers=self._headers, cookies=cookies, timeout=self._timeout, follow_redirects=True
        ) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.text

    def parse(self, html: str) -> dict[str, SectionState]:
        """解析票區頁 HTML,回傳 {票區名稱: 狀態}。"""
        soup = BeautifulSoup(html, "html.parser")
        area_urls = _extract_area_url_list(html)
        result: dict[str, SectionState] = {}
        for li in soup.select(".area-list li"):
            text = li.get_text(" ", strip=True)
            if not text:
                continue
            name = _clean_section_name(text)
            if not name:
                continue
            result[name] = self._classify(text, li, area_urls)
        return result

    @staticmethod
    def _classify(
        text: str, li, area_urls: dict[str, str] | None
    ) -> SectionState:
        """判斷單一票區狀態。

        頁面有 areaUrlList 時以「連結是否存在」為準(售完字樣僅輔助);
        沒有時退回文字與連結的啟發式判斷。
        """
        if _SUSPENDED_PATTERN.search(text):
            return SectionState.SUSPENDED
        anchor = li.find("a")
        if area_urls is not None:
            has_url = False
            disabled = False
            if anchor is not None:
                classes = anchor.get("class") or []
                disabled = "disabled" in classes
                anchor_id = anchor.get("id") or ""
                has_url = bool(anchor.get("href")) or anchor_id in area_urls
            if has_url and not disabled and not _SOLD_OUT_PATTERN.search(text):
                return SectionState.AVAILABLE
            return SectionState.SOLD_OUT
        # fallback:無 areaUrlList 的頁面(或簡化 fixtures)
        if _SOLD_OUT_PATTERN.search(text):
            return SectionState.SOLD_OUT
        if _AVAILABLE_PATTERN.search(text) or anchor is not None:
            return SectionState.AVAILABLE
        return SectionState.UNKNOWN

    def parse_title(self, html: str) -> str | None:
        """取出場次標題:優先 `h2.activityT`,退回 <title>。"""
        soup = BeautifulSoup(html, "html.parser")
        h2 = soup.find("h2", class_="activityT")
        if h2:
            title = h2.get_text(" ", strip=True)
            if title:
                return title
        if soup.title and soup.title.string:
            return soup.title.string.strip() or None
        return None
