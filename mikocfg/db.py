"""SQLite-хранилище MIKOcfg: пользователи, сессии, конфигурации, серверы, настройки."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .security import hash_password


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect() -> sqlite3.Connection:
    config.ensure_data_dir()
    con = sqlite3.connect(str(config.DB_PATH), timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 5000")
    return con


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
    is_active INTEGER NOT NULL DEFAULT 1,
    max_configs INTEGER NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_login_at TEXT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    ip TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS configs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    graph_json TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_configs_owner ON configs(owner_id);
CREATE TABLE IF NOT EXISTS call_report_schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    server_id INTEGER NOT NULL REFERENCES mikopbx_servers(id) ON DELETE CASCADE,
    enabled INTEGER NOT NULL DEFAULT 0,
    frequency TEXT NOT NULL DEFAULT 'daily' CHECK (frequency IN ('daily', 'weekly', 'monthly')),
    send_time TEXT NOT NULL DEFAULT '08:00',
    weekday INTEGER NOT NULL DEFAULT 1,
    day_of_month INTEGER NOT NULL DEFAULT 1,
    last_run_date TEXT NOT NULL DEFAULT '',
    last_attempt_at TEXT NOT NULL DEFAULT '',
    last_sent_at TEXT NOT NULL DEFAULT '',
    last_status TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_report_schedules_enabled ON call_report_schedules(enabled);
CREATE TABLE IF NOT EXISTS config_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    config_id INTEGER NOT NULL REFERENCES configs(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    graph_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_versions_config ON config_versions(config_id, revision);
CREATE TABLE IF NOT EXISTS mikopbx_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    web_url TEXT NOT NULL DEFAULT '',
    api_key_enc TEXT NOT NULL DEFAULT '',
    verify_tls INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_servers (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    server_id INTEGER NOT NULL REFERENCES mikopbx_servers(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, server_id)
);
CREATE TABLE IF NOT EXISTS baselines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    source_filename TEXT NOT NULL DEFAULT '',
    sql_text TEXT NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}',
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    created_by INTEGER NULL REFERENCES users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS notification_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    event TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exchange_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NULL,
    config_id INTEGER NULL,
    server_id INTEGER NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
"""

DEFAULT_CONFIG_COPY_LIMIT = 3
DEFAULT_NOTIFICATIONS = {
    "email": {
        "enabled": False, "host": "", "port": 587, "security": "starttls",
        "username": "", "password_enc": "", "from": "", "to": ""
    },
    "mattermost": {
        "enabled": False, "webhook_url_enc": "", "channel": "", "username": "MIKOcfg"
    },
    "webhook": {
        "enabled": False, "url_enc": "", "secret_enc": ""
    },
}


def init_db(admin_username: str | None = None, admin_password: str | None = None,
            admin_email: str | None = None, admin_full_name: str | None = None) -> dict:
    """Создаёт схему и начальные данные. Возвращает сведения о созданном админе."""
    config.ensure_data_dir()
    con = connect()
    try:
        con.executescript(SCHEMA)
        config_columns = {row["name"] for row in con.execute("PRAGMA table_info(configs)")}
        if "is_default" not in config_columns:
            con.execute("ALTER TABLE configs ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0")
            # Для существующих библиотек выбираем последнюю изменённую конфигурацию,
            # чтобы у пользователя с сохранёнными схемами сразу была конфигурация по умолчанию.
            owners = con.execute("SELECT DISTINCT owner_id FROM configs").fetchall()
            for owner in owners:
                owner_id = owner["owner_id"]
                if con.execute("SELECT 1 FROM configs WHERE owner_id=? AND is_default=1", (owner_id,)).fetchone():
                    continue
                latest = con.execute(
                    "SELECT id FROM configs WHERE owner_id=? ORDER BY updated_at DESC, id DESC LIMIT 1",
                    (owner_id,),
                ).fetchone()
                if latest:
                    con.execute("UPDATE configs SET is_default=1 WHERE id=?", (latest["id"],))
        con.execute("PRAGMA journal_mode = WAL")
        ts = now_iso()
        con.execute("INSERT OR IGNORE INTO settings(key, value_json, updated_at) VALUES(?, ?, ?)",
                    ("config_copy_limit", json.dumps(DEFAULT_CONFIG_COPY_LIMIT), ts))
        con.execute("INSERT OR IGNORE INTO settings(key, value_json, updated_at) VALUES(?, ?, ?)",
                    ("notifications", json.dumps(DEFAULT_NOTIFICATIONS, ensure_ascii=False), ts))
        con.execute("INSERT OR IGNORE INTO settings(key, value_json, updated_at) VALUES(?, ?, ?)",
                    ("mikopbx_extension_start", json.dumps(7500), ts))
        con.execute("INSERT OR IGNORE INTO settings(key, value_json, updated_at) VALUES(?, ?, ?)",
                    ("call_reports", json.dumps({"enabled": False}), ts))
        con.commit()
        created = None
        exists = con.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        if exists == 0:
            login = admin_username if admin_username is not None else (config.ADMIN_USERNAME or "admin")
            email = admin_email if admin_email is not None else (config.ADMIN_EMAIL or "admin@pbx.dgek.ru")
            full_name = admin_full_name if admin_full_name is not None else (config.ADMIN_FULL_NAME or "Администратор MIKOcfg")
            pwd = admin_password if admin_password is not None else config.ADMIN_PASSWORD
            generated = False
            if not pwd:
                pwd = secrets.token_urlsafe(12) + "7a"
                generated = True
                cred_file = config.DATA_DIR / "admin-initial.txt"
                cred_file.write_text(
                    "MIKOcfg: начальная учётная запись администратора\n"
                    f"Логин: {login}\nПароль: {pwd}\n"
                    "Смените пароль после первого входа и удалите этот файл.\n",
                    encoding="utf-8",
                )
                try:
                    os.chmod(cred_file, 0o600)
                except OSError:
                    pass
            con.execute(
                "INSERT INTO users(username,email,full_name,password_hash,role,is_active,max_configs,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (login, email.lower(), full_name, hash_password(pwd), "admin", 1, None, ts, ts),
            )
            con.commit()
            created = {"username": login, "email": email, "generated": generated}
        return {"admin": created}
    finally:
        con.close()


def get_setting(con: sqlite3.Connection, key: str, default=None):
    row = con.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row["value_json"])
    except Exception:
        return default


def set_setting(con: sqlite3.Connection, key: str, value) -> None:
    con.execute(
        "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
        (key, json.dumps(value, ensure_ascii=False), now_iso()),
    )


def get_config_copy_limit(con: sqlite3.Connection) -> int:
    try:
        return max(1, min(100, int(get_setting(con, "config_copy_limit", DEFAULT_CONFIG_COPY_LIMIT))))
    except Exception:
        return DEFAULT_CONFIG_COPY_LIMIT


def audit(con: sqlite3.Connection, user_id: int | None, action: str, detail: str = "", ip: str = "") -> None:
    con.execute("INSERT INTO audit_log(user_id, action, detail, ip, created_at) VALUES(?,?,?,?,?)",
                (user_id, action, detail[:1000], ip, now_iso()))
