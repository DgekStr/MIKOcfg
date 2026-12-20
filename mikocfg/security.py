"""Пароли, токены, CSRF и шифрование секретов средствами стандартной библиотеки."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets

from . import config

PBKDF_N = 16384
PBKDF_R = 8
PBKDF_P = 1
PBKDF_LEN = 32


def hash_password(password: str) -> str:
    """scrypt-хеш пароля с индивидуальной солью."""
    if not isinstance(password, str):
        raise ValueError("Пароль должен быть строкой")
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=PBKDF_N, r=PBKDF_R, p=PBKDF_P, dklen=PBKDF_LEN)
    return "scrypt${}${}${}${}${}".format(
        PBKDF_N, PBKDF_R, PBKDF_P,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, hash_b64 = encoded.split("$", 5)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=int(n), r=int(r), p=int(p), dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def validate_password(password: str) -> str | None:
    """Политика пароля: не короче 10 символов, буквы и цифры."""
    if not isinstance(password, str) or len(password) < 10:
        return "Пароль должен содержать не менее 10 символов."
    if len(password) > 256:
        return "Пароль слишком длинный."
    if not re.search(r"[A-Za-zА-Яа-яЁё]", password) or not re.search(r"\d", password):
        return "Пароль должен содержать буквы и цифры."
    if password.lower() in {"password12", "mikocfg2026", "qwerty12345", "admin12345"}:
        return "Этот пароль слишком простой — выберите другой."
    return None


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


# ── Обратимое шифрование секретов (Encrypt-then-MAC, CTR-подобный поток) ──────

def _keys() -> tuple[bytes, bytes]:
    material = config.get_encryption_key()
    enc_key = hashlib.sha256(b"MIKOcfg-enc:" + material).digest()
    mac_key = hashlib.sha256(b"MIKOcfg-mac:" + material).digest()
    return enc_key, mac_key


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest())
        counter += 1
    return bytes(out[:length])


def encrypt_secret(plaintext: str) -> str:
    if plaintext is None or plaintext == "":
        return ""
    enc_key, mac_key = _keys()
    data = str(plaintext).encode("utf-8")
    nonce = os.urandom(16)
    stream = _keystream(enc_key, nonce, len(data))
    cipher = bytes(a ^ b for a, b in zip(data, stream))
    tag = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()
    return "enc:v1:" + base64.urlsafe_b64encode(nonce + cipher + tag).decode("ascii")


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    if not str(token).startswith("enc:v1:"):
        raise ValueError("Неподдерживаемый формат секрета")
    enc_key, mac_key = _keys()
    raw = base64.urlsafe_b64decode(token[7:].encode("ascii"))
    if len(raw) < 16 + 32:
        raise ValueError("Повреждённый секрет")
    nonce, cipher, tag = raw[:16], raw[16:-32], raw[-32:]
    expected = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Проверка целостности секрета не пройдена")
    stream = _keystream(enc_key, nonce, len(cipher))
    return bytes(a ^ b for a, b in zip(cipher, stream)).decode("utf-8")
