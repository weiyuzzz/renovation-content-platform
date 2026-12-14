"""Password authentication for the independent account workspace."""
from hashlib import scrypt
from hmac import compare_digest
from secrets import token_bytes

from app.services.common import DomainError


def _derive(password, salt):
    return scrypt(password.encode(), salt=salt, n=32768, r=8, p=3, dklen=32, maxmem=64 * 1024 * 1024)


def hash_password(password):
    if not 12 <= len(password) <= 128 or not password.strip():
        raise DomainError(422, "PASSWORD_POLICY", "密码须为 12–128 个字符，不能全为空格。")
    salt = token_bytes(16)
    return f"scrypt-v1:{salt.hex()}:{_derive(password, salt).hex()}"


def verify_password(password, encoded):
    if not encoded:
        _derive(password, bytes(16))
        return False
    try:
        version, salt, expected = encoded.split(":")
        return version == "scrypt-v1" and compare_digest(_derive(password, bytes.fromhex(salt)), bytes.fromhex(expected))
    except ValueError:
        return False
