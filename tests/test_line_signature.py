"""LINE 簽章驗證單元測試:固定 secret + body 測試向量。"""

from notifier.channels.line_webhook.signature import compute_signature, verify_signature

SECRET = "test-channel-secret"
BODY = b'{"destination":"xxx","events":[]}'
# 以 SECRET + BODY 預先計算的 HMAC-SHA256 base64 固定向量
EXPECTED = "Nar9kNaYFghRcITnuU14a8b0mNykMqUnXTAmwwmzonE="


def test_compute_signature_fixed_vector():
    assert compute_signature(SECRET, BODY) == EXPECTED


def test_verify_accepts_correct_signature():
    sig = compute_signature(SECRET, BODY)
    assert verify_signature(SECRET, BODY, sig)


def test_verify_rejects_wrong_signature():
    assert not verify_signature(SECRET, BODY, "invalid-signature")


def test_verify_rejects_tampered_body():
    sig = compute_signature(SECRET, BODY)
    assert not verify_signature(SECRET, BODY + b" ", sig)


def test_verify_rejects_wrong_secret():
    sig = compute_signature(SECRET, BODY)
    assert not verify_signature("other-secret", BODY, sig)
