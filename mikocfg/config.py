"""Настройки окружения MIKOcfg (без внешних зависимостей)."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(os.environ.get("MIKOCFG_STATIC_DIR", str(BASE_DIR / "static")))
DATA_DIR = Path(os.environ.get("MIKOCFG_DATA_DIR", "/var/lib/mikocfg"))
DB_PATH = Path(os.environ.get("MIKOCFG_DB", str(DATA_DIR / "mikocfg.sqlite3")))
HOST = os.environ.get("MIKOCFG_HOST", "127.0.0.1")
PORT = int(os.environ.get("MIKOCFG_PORT", "8787"))
COOKIE_NAME = os.environ.get("MIKOCFG_COOKIE_NAME", "mikocfg_session")
COOKIE_SECURE = os.environ.get("MIKOCFG_COOKIE_SECURE", "auto").lower()
SESSION_HOURS = int(os.environ.get("MIKOCFG_SESSION_HOURS", "24"))
MAX_UPLOAD_BYTES = int(os.environ.get("MIKOCFG_MAX_UPLOAD_MB", "130")) * 1024 * 1024
ADMIN_USERNAME = os.environ.get("MIKOCFG_ADMIN_LOGIN", "admin")
ADMIN_PASSWORD = os.environ.get("MIKOCFG_ADMIN_PASSWORD", "")
ADMIN_EMAIL = os.environ.get("MIKOCFG_ADMIN_EMAIL", "admin@pbx.dgek.ru")
ADMIN_FULL_NAME = os.environ.get("MIKOCFG_ADMIN_NAME", "Администратор MIKOcfg")
PUBLIC_URL = os.environ.get("MIKOCFG_PUBLIC_URL", "https://pbx.dgek.ru")
ENCRYPTION_KEY = os.environ.get("MIKOCFG_ENCRYPTION_KEY", "")


def ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(DATA_DIR, 0o750)
    except OSError:
        pass


def get_encryption_key() -> bytes:
    """Возвращает ключ шифрования секретов из окружения или файла данных."""
    global ENCRYPTION_KEY
    if ENCRYPTION_KEY:
        return ENCRYPTION_KEY.encode("utf-8")
    ensure_data_dir()
    key_file = DATA_DIR / "secret.key"
    if key_file.exists():
        ENCRYPTION_KEY = key_file.read_text(encoding="utf-8").strip()
    else:
        ENCRYPTION_KEY = secrets.token_hex(32)
        key_file.write_text(ENCRYPTION_KEY + "\n", encoding="utf-8")
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
    return ENCRYPTION_KEY.encode("utf-8")
