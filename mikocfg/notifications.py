"""Уведомления MIKOcfg: электронная почта, Mattermost и произвольный webhook."""
from __future__ import annotations

import json
import smtplib
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import getaddresses

from . import __version__, db
from .security import decrypt_secret, encrypt_secret

DEFAULT_EMAIL_EVENTS = ["config.saved", "config.copied", "config.exported", "config.applied", "user.created"]
DEFAULT_CALL_REPORTS = {"enabled": False}


def _merge_defaults(raw: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    email = {**db.DEFAULT_NOTIFICATIONS["email"], **(raw.get("email") or {})}
    mattermost = {**db.DEFAULT_NOTIFICATIONS["mattermost"], **(raw.get("mattermost") or {})}
    webhook = {**db.DEFAULT_NOTIFICATIONS["webhook"], **(raw.get("webhook") or {})}
    return {"email": email, "mattermost": mattermost, "webhook": webhook}


def load_notification_config(con) -> dict:
    raw = _merge_defaults(db.get_setting(con, "notifications", {}))
    return {
        "email": {
            "enabled": bool(raw["email"].get("enabled")),
            "host": str(raw["email"].get("host", "")),
            "port": int(raw["email"].get("port", 587) or 587),
            "security": str(raw["email"].get("security", "starttls")),
            "username": str(raw["email"].get("username", "")),
            "password": decrypt_secret(str(raw["email"].get("password_enc", ""))),
            "from": str(raw["email"].get("from", "")),
            "to": str(raw["email"].get("to", "")),
        },
        "mattermost": {
            "enabled": bool(raw["mattermost"].get("enabled")),
            "webhook_url": decrypt_secret(str(raw["mattermost"].get("webhook_url_enc", ""))),
            "channel": str(raw["mattermost"].get("channel", "")),
            "username": str(raw["mattermost"].get("username", "MIKOcfg")),
        },
        "webhook": {
            "enabled": bool(raw["webhook"].get("enabled")),
            "url": decrypt_secret(str(raw["webhook"].get("url_enc", ""))),
            "secret": decrypt_secret(str(raw["webhook"].get("secret_enc", ""))),
        },
    }


def public_notification_config(con) -> dict:
    cfg = load_notification_config(con)
    return {
        "email": {
            "enabled": cfg["email"]["enabled"], "host": cfg["email"]["host"], "port": cfg["email"]["port"],
            "security": cfg["email"]["security"], "username": cfg["email"]["username"],
            "from": cfg["email"]["from"], "to": cfg["email"]["to"],
            "password_set": bool(cfg["email"]["password"]),
        },
        "mattermost": {
            "enabled": cfg["mattermost"]["enabled"], "channel": cfg["mattermost"]["channel"],
            "username": cfg["mattermost"]["username"], "webhook_set": bool(cfg["mattermost"]["webhook_url"]),
        },
        "webhook": {
            "enabled": cfg["webhook"]["enabled"],
            "url_set": bool(cfg["webhook"]["url"]), "secret_set": bool(cfg["webhook"]["secret"]),
        },
    }


def load_call_report_settings(con) -> dict:
    raw = db.get_setting(con, "call_reports", {})
    raw = raw if isinstance(raw, dict) else {}
    return {"enabled": bool(raw.get("enabled"))}


def call_reports_enabled(con) -> bool:
    return bool(load_call_report_settings(con).get("enabled"))


def call_report_smtp_ready(con) -> bool:
    email = load_notification_config(con)["email"]
    try:
        port = int(email.get("port", 0))
    except Exception:
        port = 0
    return bool(email.get("host") and email.get("from") and 1 <= port <= 65535)


def public_call_report_settings(con) -> dict:
    return {"enabled": call_reports_enabled(con), "smtp_ready": call_report_smtp_ready(con)}


def save_call_report_settings(con, incoming: dict) -> dict:
    if not isinstance(incoming, dict):
        raise ValueError("Ожидается объект настроек отчётов о звонках.")
    enabled = bool(incoming.get("enabled", False))
    if enabled:
        if not call_report_smtp_ready(con):
            raise ValueError("Для отчётов о звонках заполните SMTP-сервер, порт и адрес отправителя в блоке «Электронная почта».")
    db.set_setting(con, "call_reports", {"enabled": enabled})
    return public_call_report_settings(con)


def _valid_http_url(url: str) -> bool:
    try:
        p = urllib.parse.urlparse(url)
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False


def _split_emails(value: str) -> list[str]:
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v) for v in value)
    out = []
    for _, addr in getaddresses([value or ""]):
        addr = addr.strip()
        if addr and "@" in addr and "." in addr.split("@", 1)[1] and " " not in addr:
            out.append(addr)
    return out


def save_notification_config(con, incoming: dict) -> dict:
    if not isinstance(incoming, dict):
        raise ValueError("Ожидается объект настроек уведомлений")
    raw = _merge_defaults(db.get_setting(con, "notifications", {}))
    errors = []

    em = incoming.get("email") if isinstance(incoming.get("email"), dict) else {}
    if em:
        raw["email"]["enabled"] = bool(em.get("enabled", raw["email"].get("enabled")))
        for key in ("host", "username", "from", "to"):
            if key in em:
                raw["email"][key] = str(em.get(key) or "").strip()
        if "port" in em:
            try:
                raw["email"]["port"] = int(em.get("port") or 587)
            except Exception:
                errors.append("Некорректный порт SMTP.")
        if "security" in em:
            sec = str(em.get("security") or "starttls")
            if sec not in ("none", "starttls", "ssl"):
                errors.append("Некорректный режим шифрования SMTP.")
            else:
                raw["email"]["security"] = sec
        # Пароль передаётся только при изменении; пустое значение сохраняет прежний.
        pwd = em.get("password")
        if isinstance(pwd, str) and pwd:
            raw["email"]["password_enc"] = encrypt_secret(pwd)
        if raw["email"].get("enabled"):
            if not raw["email"].get("host"):
                errors.append("Для почты не указан SMTP-сервер.")
            if not raw["email"].get("from"):
                errors.append("Для почты не указан адрес отправителя.")
            if not _split_emails(raw["email"].get("to", "")):
                errors.append("Для почты не указан ни один корректный адрес получателя.")
            if not (1 <= int(raw["email"].get("port", 0)) <= 65535):
                errors.append("Порт SMTP должен быть в диапазоне 1–65535.")

    mm = incoming.get("mattermost") if isinstance(incoming.get("mattermost"), dict) else {}
    if mm:
        raw["mattermost"]["enabled"] = bool(mm.get("enabled", raw["mattermost"].get("enabled")))
        for key in ("channel", "username"):
            if key in mm:
                raw["mattermost"][key] = str(mm.get(key) or "").strip()
        wh = mm.get("webhook_url")
        if isinstance(wh, str) and wh:
            raw["mattermost"]["webhook_url_enc"] = encrypt_secret(wh.strip())
        if raw["mattermost"].get("enabled"):
            current_url = ""
            try:
                current_url = decrypt_secret(str(raw["mattermost"].get("webhook_url_enc", "")))
            except Exception:
                pass
            if not _valid_http_url(current_url):
                errors.append("Для Mattermost укажите корректный URL webhook (http/https).")

    wh_cfg = incoming.get("webhook") if isinstance(incoming.get("webhook"), dict) else {}
    if wh_cfg:
        raw["webhook"]["enabled"] = bool(wh_cfg.get("enabled", raw["webhook"].get("enabled")))
        url = wh_cfg.get("url")
        if isinstance(url, str) and url:
            raw["webhook"]["url_enc"] = encrypt_secret(url.strip())
        secret = wh_cfg.get("secret")
        if isinstance(secret, str) and secret:
            raw["webhook"]["secret_enc"] = encrypt_secret(secret)
        if raw["webhook"].get("enabled"):
            current = ""
            try:
                current = decrypt_secret(str(raw["webhook"].get("url_enc", "")))
            except Exception:
                pass
            if not _valid_http_url(current):
                errors.append("Для произвольного webhook укажите корректный URL (http/https).")

    if errors:
        raise ValueError(" ".join(errors))
    db.set_setting(con, "notifications", raw)
    return public_notification_config(con)


def _log(con, channel: str, event: str, ok: bool, detail: str) -> None:
    try:
        con.execute("INSERT INTO notification_log(channel, event, status, detail, created_at) VALUES(?,?,?,?,?)",
                    (channel, event, "ok" if ok else "error", (detail or "")[:800], db.now_iso()))
        con.commit()
    except Exception:
        pass


def log_delivery(con, channel: str, event: str, ok: bool, detail: str) -> None:
    """Публичная обёртка для журнала доставки (в т. ч. пользовательских отчётов)."""
    _log(con, channel, event, ok, detail)


def send_email(cfg: dict, subject: str, text: str, *, recipients=None, html: str | None = None,
               attachments: list[tuple[str, str, bytes]] | None = None) -> tuple[bool, str]:
    recipients = _split_emails(cfg.get("to", "") if recipients is None else recipients)
    if not cfg.get("host") or not cfg.get("from") or not recipients:
        return False, "SMTP не настроен: нужны сервер, отправитель и получатели."
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["from"]
    msg["To"] = ", ".join(recipients)
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    for filename, content_type, data in (attachments or []):
        maintype, _, subtype = str(content_type or "application/octet-stream").partition("/")
        msg.add_attachment(data, maintype=maintype or "application",
                           subtype=subtype or "octet-stream", filename=filename)
    port = int(cfg.get("port", 587))
    security = cfg.get("security", "starttls")
    context = ssl.create_default_context()
    try:
        if security == "ssl":
            client = smtplib.SMTP_SSL(cfg["host"], port, timeout=10, context=context)
        else:
            client = smtplib.SMTP(cfg["host"], port, timeout=10)
        with client:
            client.ehlo()
            if security == "starttls":
                client.starttls(context=context)
                client.ehlo()
            if cfg.get("username"):
                client.login(cfg["username"], cfg.get("password", ""))
            client.send_message(msg, from_addr=cfg["from"], to_addrs=recipients)
        return True, f"Письмо отправлено получателям: {len(recipients)}"
    except Exception as exc:
        return False, f"Ошибка SMTP: {exc}"


def _post_json(url: str, payload: dict, headers: dict | None = None, timeout: int = 8) -> tuple[bool, str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json; charset=utf-8", "User-Agent": f"MIKOcfg/{__version__}",
        **(headers or {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(800).decode("utf-8", "replace")
            if 200 <= resp.status < 300:
                return True, f"HTTP {resp.status}: {body[:200]}"
            return False, f"HTTP {resp.status}: {body[:200]}"
    except urllib.error.HTTPError as exc:
        body = exc.read(400).decode("utf-8", "replace")
        return False, f"HTTP {exc.code}: {body[:200]}"
    except Exception as exc:
        return False, f"Ошибка запроса: {exc}"


def send_mattermost(cfg: dict, text: str) -> tuple[bool, str]:
    url = cfg.get("webhook_url", "")
    if not _valid_http_url(url):
        return False, "URL webhook Mattermost не задан."
    payload = {"text": text}
    if cfg.get("channel"):
        payload["channel"] = cfg["channel"]
    if cfg.get("username"):
        payload["username"] = cfg["username"]
    return _post_json(url, payload)


def send_webhook(cfg: dict, event: str, text: str, data: dict | None = None) -> tuple[bool, str]:
    url = cfg.get("url", "")
    if not _valid_http_url(url):
        return False, "URL произвольного webhook не задан."
    headers = {"X-MIKOcfg-Event": event}
    if cfg.get("secret"):
        headers["X-MIKOcfg-Secret"] = cfg["secret"]
    payload = {
        "source": "MIKOcfg", "version": __version__, "event": event, "message": text,
        "data": data or {}, "timestamp": db.now_iso(),
    }
    return _post_json(url, payload, headers=headers)


def dispatch(event: str, text: str, data: dict | None = None) -> list[dict]:
    """Рассылает событие во включённые каналы. Возвращает итоги по каналам."""
    con = db.connect()
    results = []
    try:
        cfg = load_notification_config(con)
        full_text = f"**MIKOcfg · {event}**\n{text}"
        plain = f"MIKOcfg · {event}\n{text}"
        if cfg["email"]["enabled"]:
            ok, detail = send_email(cfg["email"], f"[MIKOcfg] {event}", plain)
            _log(con, "email", event, ok, detail)
            results.append({"channel": "email", "ok": ok, "detail": detail})
        if cfg["mattermost"]["enabled"]:
            ok, detail = send_mattermost(cfg["mattermost"], full_text)
            _log(con, "mattermost", event, ok, detail)
            results.append({"channel": "mattermost", "ok": ok, "detail": detail})
        if cfg["webhook"]["enabled"]:
            ok, detail = send_webhook(cfg["webhook"], event, text, data)
            _log(con, "webhook", event, ok, detail)
            results.append({"channel": "webhook", "ok": ok, "detail": detail})
    finally:
        con.close()
    return results


def notify(event: str, text: str, data: dict | None = None, synchronous: bool = False) -> list[dict] | None:
    if synchronous:
        return dispatch(event, text, data)
    def worker():
        try:
            dispatch(event, text, data)
        except Exception:
            pass
    threading.Thread(target=worker, name="mikocfg-notify", daemon=True).start()
    return None


def test_channel(channel: str) -> dict:
    if channel not in ("email", "mattermost", "webhook"):
        raise ValueError("Неизвестный канал уведомлений")
    con = db.connect()
    try:
        cfg = load_notification_config(con)
        text = f"Проверка уведомлений MIKOcfg {__version__} ({db.now_iso()}). Всё готово к работе."
        data = {"test": True}
        if channel == "email":
            ok, detail = send_email(cfg["email"], "[MIKOcfg] Проверка уведомлений", text)
        elif channel == "mattermost":
            ok, detail = send_mattermost(cfg["mattermost"], "**MIKOcfg · проверка уведомлений**\n" + text)
        else:
            ok, detail = send_webhook(cfg["webhook"], "test", text, data)
        _log(con, channel, "test", ok, detail)
        return {"ok": ok, "detail": detail, "channel": channel}
    finally:
        con.close()


def recent_logs(con, limit: int = 30) -> list[dict]:
    rows = con.execute("SELECT id, channel, event, status, detail, created_at FROM notification_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]
