"""資料模型:跨模組共用的 dataclass 定義。"""

from dataclasses import dataclass
from enum import StrEnum


class SectionState(StrEnum):
    """票區狀態。"""

    AVAILABLE = "available"  # 可購買
    SOLD_OUT = "sold_out"  # 售完
    SUSPENDED = "suspended"  # 暫停販售
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class User:
    """使用者(通道無關)。"""

    id: int
    channel: str  # 'discord' 或 'line'
    channel_user_id: str
    display_name: str | None
    is_active: bool


@dataclass(frozen=True)
class Event:
    """被監控的售票頁。"""

    id: int
    platform: str
    url: str
    title: str | None
    last_state: dict[str, str] | None
    is_active: bool


@dataclass(frozen=True)
class Subscription:
    """使用者對某 event 的訂閱。"""

    id: int
    user_id: int
    event_id: int
