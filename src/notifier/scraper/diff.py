"""清票偵測:狀態 diff 與冷卻去重邏輯。"""

from notifier.models import SectionState

_NOT_PURCHASABLE = {SectionState.SOLD_OUT, SectionState.SUSPENDED}


def diff_states(
    old: dict[str, str] | None, new: dict[str, SectionState]
) -> list[str]:
    """比較新舊 {票區: 狀態},回傳「轉為可購買」的票區清單。

    規則:票區在舊快照中為不可購買(售完/暫停),新快照中為可購買才觸發。
    首次輪詢(old 為 None)不觸發,避免對本來就有票的場次誤報。
    """
    if old is None:
        return []
    changed: list[str] = []
    for section, state in new.items():
        if state != SectionState.AVAILABLE:
            continue
        if old.get(section) in _NOT_PURCHASABLE:
            changed.append(section)
    return changed


class CooldownTracker:
    """去重冷卻:同 event 同票區在冷卻秒數內不重複產生清票事件。"""

    def __init__(self, cooldown_seconds: float):
        self._cooldown = cooldown_seconds
        self._last_fired: dict[tuple[int, str], float] = {}

    def filter(self, event_id: int, sections: list[str], now: float) -> list[str]:
        """過濾掉仍在冷卻期內的票區,並記錄本次觸發時間。"""
        allowed: list[str] = []
        for section in sections:
            key = (event_id, section)
            last = self._last_fired.get(key)
            if last is not None and now - last < self._cooldown:
                continue
            self._last_fired[key] = now
            allowed.append(section)
        return allowed
