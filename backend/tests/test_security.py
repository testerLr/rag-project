from datetime import datetime, timedelta, timezone

import jwt

from app.config import settings
from app.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_hash_password_is_not_plaintext_and_verifies():
    hashed = hash_password("s3cret-pw")

    assert hashed != "s3cret-pw"
    assert verify_password("s3cret-pw", hashed) is True
    assert verify_password("wrong-pw", hashed) is False


def test_hash_password_same_input_gives_different_hashes():
    # 加盐：同一个密码两次哈希结果必须不同，否则等于没加盐
    assert hash_password("same-pw") != hash_password("same-pw")


def test_verify_password_with_malformed_hash_returns_false():
    # 存储的哈希损坏时不能抛异常，否则登录接口会从 401 变成 500。
    assert verify_password("anything", "not-a-hash") is False
    assert verify_password("anything", "") is False
    assert verify_password("anything", "$2b$12$invalid") is False
    assert verify_password("anything", "argon2$") is False


def test_access_token_roundtrip():
    token = create_access_token("user-123")

    assert decode_access_token(token) == "user-123"


def test_expired_token_returns_none():
    now = datetime.now(timezone.utc)
    expired = jwt.encode(
        {"sub": "user-123", "iat": now, "exp": now - timedelta(seconds=1)},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )

    assert decode_access_token(expired) is None


def test_token_signed_with_wrong_secret_returns_none():
    # 密钥长度须 >=32 字节，否则 PyJWT 会发出 InsecureKeyLengthWarning 污染测试输出
    forged = jwt.encode(
        {"sub": "user-123"},
        "not-the-real-secret-but-long-enough-for-hs256",
        algorithm="HS256",
    )

    assert decode_access_token(forged) is None


def test_garbage_token_returns_none():
    assert decode_access_token("not-a-jwt-at-all") is None
