"""X-Line-Signature 驗證:HMAC-SHA256 + base64,常數時間比對。"""

import base64
import hashlib
import hmac


def compute_signature(channel_secret: str, body: bytes) -> str:
    """以 channel secret 對原始 request body 計算簽章(base64 字串)。"""
    digest = hmac.new(channel_secret.encode("utf-8"), body, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def verify_signature(channel_secret: str, body: bytes, signature: str) -> bool:
    """驗證 X-Line-Signature header 是否與 body 計算結果相符。"""
    expected = compute_signature(channel_secret, body)
    return hmac.compare_digest(expected, signature)
