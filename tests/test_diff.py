"""diff 與冷卻邏輯單元測試,不依賴網路。"""

from notifier.models import SectionState
from notifier.scraper.diff import CooldownTracker, diff_states

A = SectionState.AVAILABLE
S = SectionState.SOLD_OUT
P = SectionState.SUSPENDED


def test_sold_out_to_available_triggers():
    assert diff_states({"紅區": S.value}, {"紅區": A}) == ["紅區"]


def test_suspended_to_available_triggers():
    assert diff_states({"紅區": P.value}, {"紅區": A}) == ["紅區"]


def test_available_stays_available_no_trigger():
    assert diff_states({"紅區": A.value}, {"紅區": A}) == []


def test_available_to_sold_out_no_trigger():
    assert diff_states({"紅區": A.value}, {"紅區": S}) == []


def test_first_poll_no_trigger():
    assert diff_states(None, {"紅區": A}) == []


def test_new_section_no_trigger():
    """舊快照沒有的票區(狀態未知)不觸發,避免誤報。"""
    assert diff_states({"紅區": S.value}, {"紅區": S, "新區": A}) == []


def test_multiple_sections():
    old = {"紅區": S.value, "黃區": S.value, "綠區": A.value}
    new = {"紅區": A, "黃區": A, "綠區": A}
    assert sorted(diff_states(old, new)) == ["紅區", "黃區"]


def test_cooldown_blocks_within_window():
    tracker = CooldownTracker(cooldown_seconds=300)
    assert tracker.filter(1, ["紅區"], now=1000.0) == ["紅區"]
    assert tracker.filter(1, ["紅區"], now=1100.0) == []


def test_cooldown_allows_after_window():
    tracker = CooldownTracker(cooldown_seconds=300)
    assert tracker.filter(1, ["紅區"], now=1000.0) == ["紅區"]
    assert tracker.filter(1, ["紅區"], now=1301.0) == ["紅區"]


def test_cooldown_is_per_event_and_section():
    tracker = CooldownTracker(cooldown_seconds=300)
    assert tracker.filter(1, ["紅區"], now=1000.0) == ["紅區"]
    assert tracker.filter(2, ["紅區"], now=1001.0) == ["紅區"]  # 不同 event
    assert tracker.filter(1, ["黃區"], now=1002.0) == ["黃區"]  # 不同票區
