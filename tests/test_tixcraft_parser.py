"""tixCraft parser 單元測試:三種 fixtures 頁面,離線可跑。"""

from pathlib import Path

from notifier.models import SectionState
from notifier.scraper.tixcraft import TixcraftScraper, is_valid_ticket_url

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
    states = set(result.values())
    assert SectionState.AVAILABLE in states
    assert SectionState.SOLD_OUT in states
    assert SectionState.SUSPENDED in states


def test_parse_section_names_are_clean():
    result = TixcraftScraper().parse(load("tixcraft_area_partial.html"))
    for name in result:
        assert "剩餘" not in name
        assert "已售完" not in name


def test_parse_title():
    title = TixcraftScraper().parse_title(load("tixcraft_area_available.html"))
    assert title == "週華健 2026 台北演唱會"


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
