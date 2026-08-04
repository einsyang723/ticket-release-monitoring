"""監控迴圈進入點。

Phase 1 先提供 `--once --url <URL>` 單次抓取模式;完整監控迴圈於 Phase 5 實作。
"""

import argparse
import asyncio
import logging

import httpx

from notifier.config import get_settings
from notifier.scraper.tixcraft import TixcraftScraper

logger = logging.getLogger(__name__)


async def run_once(url: str) -> None:
    """對單一網址跑一次抓取並印出解析結果。"""
    scraper = TixcraftScraper(cookies_file=get_settings().tixcraft_cookies_file)
    try:
        html = await scraper.fetch(url)
    except httpx.HTTPError as exc:
        print(f"抓取失敗:{exc}")
        print("(tixCraft 部分頁面有反爬保護;持續 401/403 時需改用瀏覽器快照或 Playwright)")
        raise SystemExit(1) from exc
    title = scraper.parse_title(html)
    states = scraper.parse(html)
    print(f"標題: {title or '(無法取得)'}")
    if not states:
        print("(未解析到任何票區 —— 可能非票區頁,或頁面結構與 parser 假設不符)")
    for section, state in states.items():
        print(f"  {section}: {state.value}")


def main() -> None:
    """CLI 進入點。"""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s"
    )
    parser = argparse.ArgumentParser(description="tixCraft 清票監控")
    parser.add_argument("--once", action="store_true", help="對單一網址跑一次抓取")
    parser.add_argument("--url", help="tixCraft 售票頁網址")
    args = parser.parse_args()

    if args.once:
        if not args.url:
            parser.error("--once 需要搭配 --url")
        asyncio.run(run_once(args.url))
    else:
        from notifier.scraper.loop import run_loop

        asyncio.run(run_loop())


if __name__ == "__main__":
    main()
