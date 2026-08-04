"""Notifier 抽象介面與通知訊息格式(兩通道一致)。"""

from abc import ABC, abstractmethod
from datetime import datetime

from notifier.models import Event, User


def format_notification(event: Event, changed_sections: list[str], detected_at: datetime) -> str:
    """組出推播訊息:場次標題、轉為可購買的票區、偵測時間、售票頁連結。"""
    title = event.title or "(未知場次)"
    sections = "、".join(changed_sections)
    time_str = detected_at.strftime("%Y-%m-%d %H:%M:%S")
    return (
        f"🎫 清票通知!\n"
        f"場次:{title}\n"
        f"票區:{sections}\n"
        f"時間:{time_str}\n"
        f"搶購:{event.url}"
    )


class Notifier(ABC):
    """單一通道的推播介面。"""

    @abstractmethod
    async def send(self, user: User, event: Event, changed_sections: list[str]) -> bool:
        """對單一使用者推播,成功回傳 True;失敗不得 raise,回傳 False。"""
