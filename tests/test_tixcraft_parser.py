"""tixCraft parser 單元測試:三種 fixtures 頁面,離線可跑。"""

from pathlib import Path

from notifier.models import SectionState
from notifier.scraper.tixcraft import (
    TixcraftScraper,
    is_valid_ticket_url,
    load_netscape_cookies,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_parse_all_available():
    result = TixcraftScraper().parse(load("tixcraft_area_available.html"))
    assert len(result) == 3
    assert all(state == SectionState.AVAILABLE for state in result.values())


def test_parse_all_sold_out():
    result = TixcraftScraper().parse(load("tixcraft_area_soldout.html"))
    assert len(result) == 3
    assert all(state == SectionState.SOLD_OUT for state in result.values())


def test_parse_partial():
    result = TixcraftScraper().parse(load("tixcraft_area_partial.html"))
    assert result["紅2A區"] == SectionState.AVAILABLE
    assert result["黃2C區"] == SectionState.SOLD_OUT
    assert result["綠3F區"] == SectionState.SUSPENDED


def test_parse_no_url_in_area_url_list_means_not_purchasable():
    """有 <a> 但不在 areaUrlList 的票區(無購買連結)不可視為可購買。"""
    result = TixcraftScraper().parse(load("tixcraft_area_partial.html"))
    assert result["藍3B區"] == SectionState.SOLD_OUT


def test_parse_section_names_are_clean():
    result = TixcraftScraper().parse(load("tixcraft_area_partial.html"))
    assert sorted(result) == sorted(["紅2A區", "黃2C區", "綠3F區", "藍3B區"])


def test_parse_without_area_url_list_falls_back_to_heuristic():
    """無 areaUrlList 的頁面退回文字/連結啟發式判斷。"""
    html = """
    <div class="zone area-list"><ul class="area-list">
      <li><a href="#">紅區 1,000 剩餘 5</a></li>
      <li>黃區 800 已售完</li>
    </ul></div>
    """
    result = TixcraftScraper().parse(html)
    assert result["紅區"] == SectionState.AVAILABLE
    assert result["黃區"] == SectionState.SOLD_OUT


def test_parse_title_prefers_h2():
    title = TixcraftScraper().parse_title(load("tixcraft_area_available.html"))
    assert title == "週華健 2026 台北演唱會"


def test_parse_title_falls_back_to_title_tag():
    html = "<html><head><title>某場次</title></head><body></body></html>"
    assert TixcraftScraper().parse_title(html) == "某場次"


def test_parse_empty_html_returns_empty():
    assert TixcraftScraper().parse("<html><body></body></html>") == {}


def test_valid_ticket_urls():
    assert is_valid_ticket_url("https://tixcraft.com/activity/detail/27_westlife")
    assert is_valid_ticket_url("https://tixcraft.com/activity/game/27_westlife")
    assert is_valid_ticket_url("https://www.tixcraft.com/ticket/area/27_westlife/19632")


def test_invalid_ticket_urls():
    assert not is_valid_ticket_url("https://kktix.com/events/foo")
    assert not is_valid_ticket_url("http://tixcraft.com/activity/detail/x")  # 非 https
    assert not is_valid_ticket_url("https://tixcraft.com/")
    assert not is_valid_ticket_url("not a url")


def test_load_netscape_cookies(tmp_path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(
        "# Netscape HTTP Cookie File\n"
        "\n"
        ".tixcraft.com\tTRUE\t/\tTRUE\t1790000000\tSID\tabc123\n"
        ".tixcraft.com\tTRUE\t/\tFALSE\t1790000000\tlang\tzh_TW\n"
        "malformed line without enough fields\n",
        encoding="utf-8",
    )
    assert load_netscape_cookies(str(cookie_file)) == {"SID": "abc123", "lang": "zh_TW"}


def test_load_netscape_cookies_missing_file():
    assert load_netscape_cookies("/nonexistent/cookies.txt") == {}
