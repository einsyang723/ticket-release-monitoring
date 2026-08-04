"""Scraper 抽象介面:網路請求與解析分離,parser 只吃 HTML 字串。"""

from abc import ABC, abstractmethod

from notifier.models import SectionState


class Scraper(ABC):
    """票務平台爬蟲介面。"""

    @abstractmethod
    async def fetch(self, url: str) -> str:
        """抓取售票頁 HTML。"""

    @abstractmethod
    def parse(self, html: str) -> dict[str, SectionState]:
        """解析 HTML,回傳 {票區名稱: 狀態}。"""
