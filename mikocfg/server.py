"""MIKOcfg 1.0.5 — HTTP-сервер, REST API и статический web-интерфейс.

Только стандартная библиотека Python 3.12+: sqlite3, http.server, urllib, smtplib.
"""
from __future__ import annotations

import hashlib
import gzip
import html
import http.client
import calendar
import json
import math
import mimetypes
import os
import re
import secrets
import ssl
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import zlib
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import APP_NAME, USER_AGENT, __version__, calls, config, db, mikopbx, notifications, reports, security

ALLOWED_NODE_TYPES = {"start", "condition", "ivr", "queue", "extension", "external", "playback", "hangup", "timeout"}
EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
LOGIN_FAILURES: dict[str, list[float]] = {}
WEB_PROXY_PREFIX = "/mikopbx-web/"
WEB_PROXY_ROOTS = ("/admin-cabinet/", "/pbxcore/", "/api/", "/sounds/", "/storage/")
WEB_PROXY_ROOTS_RE = re.compile("|".join(re.escape(root) for root in WEB_PROXY_ROOTS))
WEB_PROXY_JARS: dict[tuple[str, int], dict[str, str]] = {}
WEB_PROXY_LOCK = threading.Lock()
WEB_PROXY_POOL: dict[tuple, list] = {}
WEB_PROXY_POOL_LOCK = threading.Lock()
WEB_PROXY_POOL_MAX = 8
WEB_PROXY_VISIBILITY_SCRIPT = (
    "<script>(function(){if(window.__mikocfgVisibilityPauseInstalled)return;"
    "window.__mikocfgVisibilityPauseInstalled=true;"
    "var nativeSetInterval=window.setInterval;"
    "window.setInterval=function(fn,delay){var args=Array.prototype.slice.call(arguments,2);"
    "return nativeSetInterval(function(){if(!document.hidden)return fn.apply(this,args);},delay);};})();</script>"
)
REPORT_SCHEDULE_FREQUENCIES = ("daily", "weekly", "monthly")
REPORT_SCHEDULE_PERIODS = {"daily": "day", "weekly": "week", "monthly": "month"}


class ApiError(Exception):
    def __init__(self, status: int, message: str, data=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.data = data


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _parse_iso(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _email_ok(value: str) -> bool:
    return bool(value and len(value) <= 254 and EMAIL_RE.match(value))


def _json_dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _safe_json_loads(text, default=None):
    try:
        return json.loads(text) if text else default
    except Exception:
        return default


def validate_graph(graph) -> dict:
    """Структурная проверка схемы перед сохранением (семантику проверяет редактор)."""
    if not isinstance(graph, dict) or graph.get("version") != 1:
        raise ApiError(422, "Схема должна быть объектом с полем version: 1.")
    nodes, edges = graph.get("nodes"), graph.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise ApiError(422, "Поля nodes и edges должны быть массивами.")
    if len(nodes) > 500 or len(edges) > 2500:
        raise ApiError(422, "Схема слишком большая (до 500 блоков и 2500 связей).")
    out_nodes, ids, used_ports = [], set(), set()
    for i, n in enumerate(nodes):
        if not isinstance(n, dict):
            raise ApiError(422, f"Блок №{i + 1}: ожидается объект.")
        nid = str(n.get("id") or "").strip()
        if not nid or len(nid) > 64 or nid in ids:
            raise ApiError(422, f"Блок №{i + 1}: некорректный или повторяющийся id.")
        ntype = n.get("type")
        if ntype not in ALLOWED_NODE_TYPES:
            raise ApiError(422, f"Блок №{i + 1}: неизвестный тип «{ntype}».")
        if not isinstance(n.get("x"), (int, float)) or not isinstance(n.get("y"), (int, float)) or not math.isfinite(n["x"]) or not math.isfinite(n["y"]):
            raise ApiError(422, f"Блок №{i + 1}: координаты x и y должны быть числами.")
        props = n.get("props", {})
        if not isinstance(props, dict):
            raise ApiError(422, f"Блок №{i + 1}: props должен быть объектом.")
        props = _safe_json_loads(_json_dump(props), {})
        if not isinstance(props, dict):
            raise ApiError(422, f"Блок №{i + 1}: props должен быть объектом.")
        ids.add(nid)
        out_nodes.append({"id": nid, "type": ntype, "x": round(float(n["x"]), 2), "y": round(float(n["y"]), 2), "props": props})
    out_edges, edge_ids = [], set()
    for i, e in enumerate(edges):
        if not isinstance(e, dict):
            raise ApiError(422, f"Связь №{i + 1}: ожидается объект.")
        eid = str(e.get("id") or "").strip()
        if not eid or len(eid) > 64 or eid in edge_ids:
            raise ApiError(422, f"Связь №{i + 1}: некорректный или повторяющийся id.")
        efrom, eto, fport = str(e.get("from") or ""), str(e.get("to") or ""), str(e.get("fromPort") or "")
        if efrom not in ids or eto not in ids:
            raise ApiError(422, f"Связь №{i + 1}: ссылка на несуществующий блок.")
        if efrom == eto:
            raise ApiError(422, f"Связь №{i + 1}: связь блока с самим собой недопустима.")
        if str(e.get("toPort") or "") != "in":
            raise ApiError(422, f"Связь №{i + 1}: toPort должен быть \"in\".")
        if not fport or len(fport) > 40 or (efrom, fport) in used_ports:
            raise ApiError(422, f"Связь №{i + 1}: некорректный fromPort или выход уже используется.")
        src = next((n for n in out_nodes if n["id"] == efrom), None)
        tgt = next((n for n in out_nodes if n["id"] == eto), None)
        if src["type"] == "hangup" or tgt["type"] == "start":
            raise ApiError(422, f"Связь №{i + 1}: неподходящие типы блоков для соединения.")
        edge_ids.add(eid)
        used_ports.add((efrom, fport))
        out_edges.append({"id": eid, "from": efrom, "fromPort": fport, "to": eto, "toPort": "in"})
    result = {"version": 1, "nodes": out_nodes, "edges": out_edges}
    if len(_json_dump(result).encode("utf-8")) > 2 * 1024 * 1024:
        raise ApiError(422, "Схема больше 2 МБ — сократите тексты в блоках.")
    return result


def _user_public(row, con=None) -> dict:
    out = {
        "id": row["id"], "username": row["username"], "email": row["email"], "full_name": row["full_name"],
        "role": row["role"], "is_active": bool(row["is_active"]), "max_configs": row["max_configs"],
        "created_at": row["created_at"], "updated_at": row["updated_at"], "last_login_at": row["last_login_at"],
    }
    if con is not None:
        out["config_count"] = con.execute("SELECT COUNT(*) FROM configs WHERE owner_id=?", (row["id"],)).fetchone()[0]
        out["server_ids"] = [r[0] for r in con.execute("SELECT server_id FROM user_servers WHERE user_id=? ORDER BY server_id", (row["id"],))]
    return out


def _cfg_limit(con, user_row) -> int:
    if user_row["max_configs"] is not None:
        return max(1, min(100, int(user_row["max_configs"])))
    return db.get_config_copy_limit(con)


def _bool_value(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _set_default_config(con, owner_id: int, cfg_id: int, value: bool) -> None:
    if value:
        con.execute("UPDATE configs SET is_default=0 WHERE owner_id=?", (owner_id,))
        con.execute("UPDATE configs SET is_default=1 WHERE id=? AND owner_id=?", (cfg_id, owner_id))
    else:
        con.execute("UPDATE configs SET is_default=0 WHERE id=? AND owner_id=?", (cfg_id, owner_id))


def _config_row(con, cfg_id: int, user_id: int):
    row = con.execute("SELECT * FROM configs WHERE id=? AND owner_id=?", (cfg_id, user_id)).fetchone()
    if not row:
        raise ApiError(404, "Конфигурация не найдена.")
    return row


def _config_item(row, con=None, with_graph=False) -> dict:
    graph = _safe_json_loads(row["graph_json"], {"version": 1, "nodes": [], "edges": []})
    plan = _safe_json_loads(row["payload_json"], {})
    item = {
        "id": row["id"], "owner_id": row["owner_id"], "name": row["name"], "description": row["description"],
        "blocks": len(graph.get("nodes", [])), "edges": len(graph.get("edges", [])), "revision": row["revision"],
        "is_default": bool(row["is_default"]),
        "created_at": row["created_at"], "updated_at": row["updated_at"],
        "plan_stats": plan.get("stats", {}) if isinstance(plan, dict) else {},
        "warnings": plan.get("warnings", []) if isinstance(plan, dict) else [],
    }
    if with_graph:
        item["graph"] = graph
        item["plan"] = plan
    return item


def _server_public(row, con=None, with_key_flag=True) -> dict:
    out = {
        "id": row["id"], "name": row["name"], "base_url": row["base_url"], "web_url": row["web_url"] or row["base_url"],
        "verify_tls": bool(row["verify_tls"]), "enabled": bool(row["enabled"]), "notes": row["notes"],
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }
    if with_key_flag:
        out["has_api_key"] = bool(row["api_key_enc"])
    if con is not None:
        out["user_ids"] = [r[0] for r in con.execute("SELECT user_id FROM user_servers WHERE server_id=? ORDER BY user_id", (row["id"],))]
    return out


def _accessible_server(con, user_row, server_id: int, require_enabled=True, require_assigned=False):
    row = con.execute("SELECT * FROM mikopbx_servers WHERE id=?", (server_id,)).fetchone()
    if not row:
        raise ApiError(404, "Сервер MikoPBX не найден.")
    if user_row["role"] != "admin" or require_assigned:
        allowed = con.execute("SELECT 1 FROM user_servers WHERE user_id=? AND server_id=?", (user_row["id"], server_id)).fetchone()
        if not allowed:
            raise ApiError(403, "Вам не назначен доступ к этому серверу MikoPBX.")
    if require_enabled and not row["enabled"]:
        raise ApiError(409, "Сервер MikoPBX отключён администратором.")
    return row


def _make_client(server_row) -> mikopbx.MikoPBXClient:
    key = security.decrypt_secret(server_row["api_key_enc"]) if server_row["api_key_enc"] else ""
    return mikopbx.MikoPBXClient(server_row["base_url"], key, bool(server_row["verify_tls"]))


def _web_prefix(server_id: int) -> str:
    return f"{WEB_PROXY_PREFIX}{server_id}/"


def _web_cookie_header(token_hash: str, server_id: int) -> str:
    with WEB_PROXY_LOCK:
        jar = WEB_PROXY_JARS.get((token_hash, server_id)) or {}
        return "; ".join(f"{name}={value}" for name, value in jar.items())


def _web_store_cookies(token_hash: str, server_id: int, set_cookies: list[str]) -> None:
    if not set_cookies:
        return
    key = (token_hash, server_id)
    with WEB_PROXY_LOCK:
        jar = WEB_PROXY_JARS.setdefault(key, {})
        for header in set_cookies:
            parts = [part.strip() for part in str(header).split(";")]
            if not parts or "=" not in parts[0]:
                continue
            name, value = parts[0].split("=", 1)
            name, value = name.strip(), value.strip()
            if not name:
                continue
            expired = not value
            for attr in parts[1:]:
                low = attr.lower()
                if low.startswith("max-age="):
                    try:
                        expired = int(attr.split("=", 1)[1].strip()) <= 0
                    except Exception:
                        pass
                elif low.startswith("expires="):
                    try:
                        expired = parsedate_to_datetime(attr.split("=", 1)[1].strip()) <= datetime.now(timezone.utc)
                    except Exception:
                        pass
            if expired:
                jar.pop(name, None)
            else:
                jar[name] = value
        if not jar:
            WEB_PROXY_JARS.pop(key, None)


def _web_clear_session(token_hash: str) -> None:
    with WEB_PROXY_LOCK:
        for key in [key for key in WEB_PROXY_JARS if key[0] == token_hash]:
            WEB_PROXY_JARS.pop(key, None)


def _web_clear_server(server_id: int) -> None:
    with WEB_PROXY_LOCK:
        for key in [key for key in WEB_PROXY_JARS if key[1] == server_id]:
            WEB_PROXY_JARS.pop(key, None)


def _web_pool_key(parsed, verify_tls: bool) -> tuple:
    return (parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), bool(verify_tls))


def _web_take_connection(key: tuple):
    with WEB_PROXY_POOL_LOCK:
        pool = WEB_PROXY_POOL.get(key) or []
        if pool:
            return pool.pop()
    return None


def _web_return_connection(key: tuple, conn) -> bool:
    with WEB_PROXY_POOL_LOCK:
        pool = WEB_PROXY_POOL.setdefault(key, [])
        if len(pool) < WEB_PROXY_POOL_MAX:
            pool.append(conn)
            return True
    try:
        conn.close()
    except Exception:
        pass
    return False


def _web_close_pool() -> None:
    with WEB_PROXY_POOL_LOCK:
        connections = [conn for pool in WEB_PROXY_POOL.values() for conn in pool]
        WEB_PROXY_POOL.clear()
    for conn in connections:
        try:
            conn.close()
        except Exception:
            pass


def _web_make_connection(parsed, verify_tls: bool):
    if parsed.scheme == "https":
        context = ssl.create_default_context()
        if not verify_tls:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        return http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=30, context=context)
    return http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=30)


def _web_inject_visibility_pause(text: str) -> str:
    if "__mikocfgVisibilityPauseInstalled" in text:
        return text
    match = re.search(r"</body\s*>", text, re.I)
    if match:
        return text[:match.start()] + WEB_PROXY_VISIBILITY_SCRIPT + text[match.start():]
    return text + WEB_PROXY_VISIBILITY_SCRIPT


def _rewrite_web_text(text: str, prefix: str, origins: list[str]) -> str:
    if not text:
        return text
    marker = "\x00MIKOPBX_PROXY_PREFIX\x00"
    text = text.replace(prefix, marker)
    for origin in origins:
        text = text.replace(origin + "/", marker)
    text = WEB_PROXY_ROOTS_RE.sub(lambda match: prefix + match.group(0).lstrip("/"), text)
    return text.replace(marker, prefix)


def _rewrite_web_location(location: str, prefix: str, origins: list[str]) -> str:
    if not location:
        return location
    if location.startswith(prefix):
        return location
    if location.startswith("//"):
        rest = location[2:]
        host, _, suffix = rest.partition("/")
        for origin in origins:
            if host == urllib.parse.urlsplit(origin).netloc:
                return prefix + suffix.lstrip("/")
        return location
    for origin in origins:
        if location == origin:
            return prefix
        if location.startswith(origin + "/"):
            return prefix + location[len(origin) + 1:]
    if location.startswith("/") and not location.startswith("//"):
        return prefix + location.lstrip("/")
    return location


def _query_value(query: dict, key: str, default: str = "") -> str:
    value = query.get(key)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    return str(value if value is not None else default).strip()


def _miko_api_error(exc: mikopbx.MikoPBXError, prefix: str, not_found: str | None = None) -> ApiError:
    if exc.status == 404:
        return ApiError(404, not_found or f"{prefix}: {exc}")
    if exc.status == 422:
        return ApiError(422, f"{prefix}: {exc}")
    return ApiError(502, f"{prefix}: {exc}")


def _extension_start(con) -> int:
    try:
        return max(100, int(db.get_setting(con, "mikopbx_extension_start", 7500)))
    except Exception:
        return 7500


def _accessible_report_servers(con, user_row) -> list[dict]:
    rows = con.execute(
        "SELECT s.* FROM mikopbx_servers s JOIN user_servers us ON us.server_id=s.id "
        "WHERE us.user_id=? ORDER BY s.id",
        (user_row["id"],),
    ).fetchall()
    return [{"id": row["id"], "name": row["name"], "enabled": bool(row["enabled"])} for row in rows]


def _report_schedule_due(schedule, now: datetime, check_last_run: bool = True) -> bool:
    if not _bool_value(schedule["enabled"]):
        return False
    today = now.date()
    if check_last_run and str(schedule["last_run_date"] or "") == today.isoformat():
        return False
    frequency = str(schedule["frequency"] or "daily")
    if frequency == "daily":
        due_day = True
    elif frequency == "weekly":
        due_day = today.isoweekday() == int(schedule["weekday"] or 1)
    elif frequency == "monthly":
        last_day = calendar.monthrange(today.year, today.month)[1]
        due_day = today.day == min(int(schedule["day_of_month"] or 1), last_day)
    else:
        return False
    if not due_day:
        return False
    try:
        hour, minute = [int(part) for part in str(schedule["send_time"] or "08:00").split(":", 1)]
    except Exception:
        hour, minute = 8, 0
    return now.hour > hour or (now.hour == hour and now.minute >= minute)


def _report_schedule_public(row) -> dict:
    if not row:
        return {
            "enabled": False, "server_id": None, "frequency": "daily", "send_time": "08:00",
            "weekday": 1, "day_of_month": 1, "last_run_date": "", "last_attempt_at": "",
            "last_sent_at": "", "last_status": "", "last_error": "",
        }
    return {
        "enabled": bool(row["enabled"]), "server_id": row["server_id"],
        "frequency": row["frequency"], "send_time": row["send_time"],
        "weekday": row["weekday"], "day_of_month": row["day_of_month"],
        "last_run_date": row["last_run_date"], "last_attempt_at": row["last_attempt_at"],
        "last_sent_at": row["last_sent_at"], "last_status": row["last_status"],
        "last_error": row["last_error"],
    }


def _report_schedule_payload(con, user_row) -> dict:
    row = con.execute("SELECT * FROM call_report_schedules WHERE user_id=?", (user_row["id"],)).fetchone()
    report = notifications.public_call_report_settings(con)
    report["available"] = bool(report.get("enabled") and report.get("smtp_ready"))
    now_local = datetime.now()
    offset = now_local.astimezone().strftime("%z")
    tz_label = f"UTC{offset[:3]}:{offset[3:]}" if re.fullmatch(r"[+-]\d{4}", offset) else (now_local.astimezone().strftime("%Z") or "local")
    return {
        "ok": True,
        "schedule": _report_schedule_public(row),
        "servers": _accessible_report_servers(con, user_row),
        "report": report,
        "recipient": str(user_row["email"] or ""),
        "server_time": now_local.isoformat(timespec="seconds"),
        "timezone": tz_label,
    }


def _send_call_report(con, user_row, server_row, data: dict, *, today: date | None = None,
                      audit_action: str = "calls.report", ip: str = "") -> dict:
    if not notifications.call_reports_enabled(con):
        raise ApiError(403, "Администратор не включил отправку отчётов о звонках на email.")
    if not notifications.call_report_smtp_ready(con):
        raise ApiError(409, "Почтовый сервер для отчётов не настроен администратором MIKOcfg.")
    recipient = str(user_row["email"] or "").strip()
    if not _email_ok(recipient):
        raise ApiError(409, "В профиле пользователя не указан корректный email.")
    try:
        report_data = calls.apply_report_period(data, today=today)
        filters = calls.parse_filters(report_data)
    except ValueError as exc:
        raise ApiError(422, str(exc))
    filters["grouped"] = True
    filters["limit"] = calls.SUMMARY_BATCH
    filters["offset"] = 0
    client = _make_client(server_row)
    try:
        collected = calls.collect_calls(client, filters, max_groups=reports.REPORT_MAX_GROUPS)
    except mikopbx.MikoPBXError as exc:
        raise _miko_api_error(exc, "Не удалось получить журнал звонков для отчёта")
    summary = calls.summarize_items(collected["items"], collected["total"], True, reports.REPORT_MAX_GROUPS)
    report = reports.build_call_report(server_row["name"], filters, collected, summary, recipient)
    email_cfg = notifications.load_notification_config(con)["email"]
    ok, detail = notifications.send_email(
        email_cfg, report["subject"], report["text"], recipients=recipient,
        html=report["html"], attachments=report["attachments"],
    )
    notifications.log_delivery(con, "email", "calls.report", ok, detail)
    db.audit(con, user_row["id"], audit_action,
             f"server #{server_row['id']} {filters['dateFrom']}..{filters['dateTo']} -> {recipient}: {'ok' if ok else 'error'}",
             ip)
    con.commit()
    if not ok:
        raise ApiError(502, f"Не удалось отправить отчёт: {detail}")
    return {
        "ok": True,
        "message": f"Отчёт отправлен на {recipient}",
        "recipient": recipient,
        "server": {"id": server_row["id"], "name": server_row["name"]},
        "period": report_data.get("period"),
        "dateFrom": filters["dateFrom"],
        "dateTo": filters["dateTo"],
        "total": collected["total"],
        "scanned": collected["scanned"],
        "truncated": collected["truncated"],
        "summary": summary,
    }


def _save_report_schedule(con, user_row, data: dict, ip: str = "") -> dict:
    if not isinstance(data, dict):
        raise ApiError(422, "Ожидается JSON-объект расписания отчётов.")
    enabled = _bool_value(data.get("enabled"))
    frequency = str(data.get("frequency") or "daily").strip().lower()
    if frequency not in REPORT_SCHEDULE_FREQUENCIES:
        raise ApiError(422, "Частота должна быть daily, weekly или monthly.")
    send_time = str(data.get("send_time") or "08:00").strip()
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", send_time):
        raise ApiError(422, "Время отправки должно быть в формате ЧЧ:ММ.")
    try:
        weekday = int(data.get("weekday") or 1)
    except Exception:
        weekday = 0
    if not 1 <= weekday <= 7:
        raise ApiError(422, "День недели должен быть от 1 (понедельник) до 7 (воскресенье).")
    try:
        day_of_month = int(data.get("day_of_month") or 1)
    except Exception:
        day_of_month = 0
    if not 1 <= day_of_month <= 31:
        raise ApiError(422, "День месяца должен быть от 1 до 31.")
    raw_sid = str(data.get("server_id") or "").strip()
    if not raw_sid.isdigit():
        raise ApiError(422, "Выберите сервер MikoPBX для отчёта.")
    server = _accessible_server(con, user_row, int(raw_sid), require_enabled=enabled, require_assigned=True)
    if enabled:
        if not notifications.call_reports_enabled(con):
            raise ApiError(409, "Администратор не включил отправку отчётов о звонках на email.")
        if not notifications.call_report_smtp_ready(con):
            raise ApiError(409, "Почтовый сервер для отчётов не настроен администратором MIKOcfg.")
        if not _email_ok(str(user_row["email"] or "")):
            raise ApiError(409, "Укажите корректный email в профиле.")
    existing = con.execute("SELECT * FROM call_report_schedules WHERE user_id=?", (user_row["id"],)).fetchone()
    now = datetime.now()
    today = now.date().isoformat()
    last_run_date = str(existing["last_run_date"] or "") if existing else ""
    candidate = {"enabled": True, "frequency": frequency, "send_time": send_time,
                 "weekday": weekday, "day_of_month": day_of_month, "last_run_date": ""}
    if enabled and last_run_date != today and _report_schedule_due(candidate, now, check_last_run=False):
        last_run_date = today
    stamp = db.now_iso()
    if existing:
        con.execute(
            "UPDATE call_report_schedules SET server_id=?, enabled=?, frequency=?, send_time=?, weekday=?, "
            "day_of_month=?, last_run_date=?, updated_at=? WHERE user_id=?",
            (server["id"], 1 if enabled else 0, frequency, send_time, weekday, day_of_month, last_run_date, stamp, user_row["id"]),
        )
    else:
        con.execute(
            "INSERT INTO call_report_schedules(user_id, server_id, enabled, frequency, send_time, weekday, "
            "day_of_month, last_run_date, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (user_row["id"], server["id"], 1 if enabled else 0, frequency, send_time, weekday, day_of_month,
             last_run_date, stamp, stamp),
        )
    db.audit(con, user_row["id"], "calls.schedule.update",
             f"enabled={enabled} freq={frequency} time={send_time} server #{server['id']}", ip)
    con.commit()
    return con.execute("SELECT * FROM call_report_schedules WHERE user_id=?", (user_row["id"],)).fetchone()


def _record_report_schedule_attempt(con, user_id: int, run_date: str, status: str, error: str = "") -> None:
    now = db.now_iso()
    con.execute(
        "UPDATE call_report_schedules SET last_run_date=?, last_attempt_at=?, "
        "last_sent_at=CASE WHEN ?='ok' THEN ? ELSE last_sent_at END, last_status=?, last_error=?, updated_at=? "
        "WHERE user_id=?",
        (run_date, now, status, now, status, str(error or "")[:1000], now, user_id),
    )
    con.commit()


def run_due_call_reports(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now()
    today = now.date().isoformat()
    con = db.connect()
    try:
        rows = con.execute(
            "SELECT s.* FROM call_report_schedules s JOIN users u ON u.id=s.user_id "
            "WHERE s.enabled=1 AND u.is_active=1 ORDER BY s.id"
        ).fetchall()
        due = [row["user_id"] for row in rows if _report_schedule_due(row, now)]
    finally:
        con.close()
    results = []
    for user_id in due:
        con = db.connect()
        try:
            schedule = con.execute("SELECT * FROM call_report_schedules WHERE user_id=?", (user_id,)).fetchone()
            if not schedule or not _bool_value(schedule["enabled"]):
                continue
            user_row = con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
            if not user_row or not user_row["is_active"]:
                continue
            status, error, result = "ok", "", None
            try:
                server_row = _accessible_server(con, user_row, int(schedule["server_id"]), require_assigned=True)
                period = REPORT_SCHEDULE_PERIODS.get(str(schedule["frequency"] or "daily"), "day")
                result = _send_call_report(
                    con, user_row, server_row, {"period": period}, today=now.date() - timedelta(days=1),
                    audit_action="calls.report.scheduled", ip="scheduler",
                )
            except ApiError as exc:
                status, error = "error", exc.message
            except Exception as exc:
                status, error = "error", f"Внутренняя ошибка: {exc}"
                sys.stderr.write("MIKOcfg report scheduler error: %s\n%s\n" % (exc, traceback.format_exc()))
            _record_report_schedule_attempt(con, user_id, today, status, error)
            results.append({"user_id": user_id, "status": status, "error": error, "report": result})
        finally:
            con.close()
    return results


def _call_report_scheduler_loop() -> None:
    while True:
        try:
            run_due_call_reports()
        except Exception as exc:
            sys.stderr.write("MIKOcfg report scheduler loop error: %s\n%s\n" % (exc, traceback.format_exc()))
        time.sleep(30)


def _baseline_raw(con, baseline_id):
    row = con.execute("SELECT * FROM baselines WHERE id=?", (baseline_id,)).fetchone()
    if not row:
        raise ApiError(404, "Базовый образец MikoPBX не найден.")
    meta = _safe_json_loads(row["meta_json"], {})
    return row, meta


def _default_baseline(con):
    return con.execute("SELECT * FROM baselines WHERE is_default=1 ORDER BY id LIMIT 1").fetchone()


def _log_exchange(con, user_id, config_id, server_id, action, status, detail=""):
    con.execute("INSERT INTO exchange_events(user_id, config_id, server_id, action, status, detail, created_at) VALUES(?,?,?,?,?,?,?)",
                (user_id, config_id, server_id, action, status, (detail or "")[:1000], db.now_iso()))


def _public_baseline(row) -> dict:
    meta = _safe_json_loads(row["meta_json"], {})
    return {
        "id": row["id"], "name": row["name"], "source_filename": row["source_filename"], "is_default": bool(row["is_default"]),
        "created_at": row["created_at"], "tables_count": meta.get("tables_count"),
        "routing_counts": meta.get("routing_counts", {}),
        "extensions_count": len(meta.get("extensions", [])),
        "extensions": meta.get("extensions", []),
        "sound_files": meta.get("sound_files", []),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = f"MIKOcfg/{__version__}"
    protocol_version = "HTTP/1.1"

    # ── базовые ответы ───────────────────────────────────────────────────────
    def log_message(self, fmt, *args):
        if str(getattr(self, "path", "")).startswith(WEB_PROXY_PREFIX):
            return
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def _headers(self, status, content_type, length, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()

    def send_json(self, status, payload, extra_headers=None):
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(raw), extra_headers)
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_bytes(self, status, data: bytes, content_type: str, filename: str | None = None):
        headers = []
        if filename:
            headers.append(("Content-Disposition", f"attachment; filename=\"{filename}\""))
        self._headers(status, content_type, len(data), headers)
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _error(self, status, message, data=None):
        payload = {"ok": False, "error": message}
        if data is not None:
            payload["data"] = data
        self.send_json(status, payload)

    def _read_body(self, limit=3 * 1024 * 1024) -> bytes:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "Некорректный Content-Length.")
        if length < 0 or length > limit:
            raise ApiError(413, "Слишком большой запрос.")
        if length == 0:
            return b""
        return self.rfile.read(length)

    def _json_body(self) -> dict:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            raise ApiError(400, "Ожидается корректный JSON.")
        if not isinstance(data, dict):
            raise ApiError(400, "Ожидается JSON-объект.")
        return data

    def _ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[0].strip()
        return self.client_address[0] if self.client_address else ""

    def _is_https(self) -> bool:
        return (self.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower() == "https"
                or "pbx.dgek.ru" in self.headers.get("Host", "").lower())

    def _cookie_secure(self) -> bool:
        mode = config.COOKIE_SECURE
        if mode in ("1", "true", "yes", "always"):
            return True
        if mode in ("0", "false", "no", "never"):
            return False
        return self._is_https()

    # ── сессии и авторизация ────────────────────────────────────────────────
    def _cookie_token(self) -> str:
        raw = self.headers.get("Cookie", "")
        if not raw:
            return ""
        try:
            c = SimpleCookie()
            c.load(raw)
            return c[config.COOKIE_NAME].value if config.COOKIE_NAME in c else ""
        except Exception:
            return ""

    def _session_cookie_header(self, token: str, max_age: int) -> tuple:
        parts = [f"{config.COOKIE_NAME}={token}", "Path=/", "HttpOnly", "SameSite=Lax", f"Max-Age={max_age}"]
        if self._cookie_secure():
            parts.append("Secure")
        return ("Set-Cookie", "; ".join(parts))

    def _auth(self, con, admin: bool = False, csrf: bool = False):
        if getattr(self, "_auth_cache", None) is not None:
            sess = self._auth_cache
        else:
            token = self._cookie_token()
            sess = None
            if token:
                th = hashlib.sha256(token.encode("utf-8")).hexdigest()
                row = con.execute(
                    "SELECT s.*, u.username, u.email, u.full_name, u.role, u.is_active, u.max_configs, "
                    "u.created_at AS user_created_at, u.last_login_at FROM sessions s JOIN users u ON u.id=s.user_id "
                    "WHERE s.token_hash=?", (th,)
                ).fetchone()
                if row:
                    exp = _parse_iso(row["expires_at"])
                    if exp and exp > _now() and row["is_active"]:
                        con.execute("UPDATE sessions SET last_seen_at=? WHERE token_hash=?", (db.now_iso(), th))
                        con.commit()
                        user = {"id": row["user_id"], "username": row["username"], "email": row["email"], "full_name": row["full_name"],
                                "role": row["role"], "is_active": row["is_active"], "max_configs": row["max_configs"]}
                        sess = {"user": user, "session": {"csrf_token": row["csrf_token"], "token_hash": th, "expires_at": row["expires_at"]}}
            self._auth_cache = sess
        if not sess:
            raise ApiError(401, "Требуется вход в MIKOcfg.")
        if admin and sess["user"]["role"] != "admin":
            raise ApiError(403, "Требуются права администратора.")
        if csrf and self.headers.get("X-CSRF-Token", "") != sess["session"]["csrf_token"]:
            raise ApiError(403, "Недействительный CSRF-токен. Обновите страницу.")
        return sess

    def _create_session(self, con, user_id: int) -> tuple[str, str]:
        token = security.new_token(32)
        csrf = security.new_token(24)
        th = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = _now()
        self._pending_cookie = self._session_cookie_header(token, config.SESSION_HOURS * 3600)
        con.execute("INSERT INTO sessions(token_hash, user_id, csrf_token, created_at, expires_at, last_seen_at, ip, user_agent) VALUES(?,?,?,?,?,?,?,?)",
                    (th, user_id, csrf, _iso(now), _iso(now + timedelta(hours=config.SESSION_HOURS)), _iso(now), self._ip(), self.headers.get("User-Agent", "")[:300]))
        return token, csrf

    def _auth_me_payload(self, con, sess):
        user_row = con.execute("SELECT * FROM users WHERE id=?", (sess["user"]["id"],)).fetchone()
        return {"ok": True, "user": _user_public(user_row, con), "csrfToken": sess["session"]["csrf_token"],
                "settings": {"config_copy_limit": db.get_config_copy_limit(con)}, "version": __version__}

    # ── обработка запросов ───────────────────────────────────────────────────
    def do_GET(self): self._handle("GET")
    def do_HEAD(self): self._handle("HEAD")
    def do_POST(self): self._handle("POST")
    def do_PUT(self): self._handle("PUT")
    def do_PATCH(self): self._handle("PATCH")
    def do_DELETE(self): self._handle("DELETE")

    def _handle(self, method: str):
        self._auth_cache = None
        self._pending_cookie = None
        # Некоторые API-обработчики не читают тело запроса (например, copy/apply).
        # Закрываем соединение после такого запроса, чтобы нечитать остатки тела
        # как начало следующего HTTP-запроса в keep-alive соединении.
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            self.close_connection = True
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if path.startswith(WEB_PROXY_PREFIX):
                self._proxy_mikopbx_web(method, path, parsed.query)
            elif path.startswith("/api/"):
                self._dispatch_api(method, path, query)
            elif method in ("GET", "HEAD"):
                self._serve_static(path)
            else:
                self._error(405, "Метод не поддерживается.")
        except ApiError as exc:
            self._error(exc.status, exc.message, exc.data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            sys.stderr.write("MIKOcfg internal error: %s\n%s\n" % (exc, traceback.format_exc()))
            try:
                self._error(500, "Внутренняя ошибка сервера MIKOcfg.")
            except Exception:
                pass

    def _web_error(self, status: int, message: str, wants_json: bool = False):
        if wants_json:
            return self.send_json(status, {"result": False, "messages": {"error": [message]}})
        body = (
            "<!doctype html><html lang=\"ru\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>Веб-интерфейс MikoPBX</title></head>"
            "<body style=\"margin:0;padding:32px;background:#0d1320;color:#e8eefb;font:14px/1.6 system-ui,sans-serif\">"
            "<div style=\"max-width:560px;margin:8vh auto;padding:24px;border:1px solid rgba(255,255,255,.14);border-radius:16px;background:#151d30\">"
            f"<h2 style=\"margin:0 0 10px;font-size:20px\">Веб-интерфейс MikoPBX недоступен</h2>"
            f"<p style=\"margin:0;color:#a9b7d2\">{html.escape(message)}</p></div></body></html>"
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _proxy_mikopbx_web(self, method: str, path: str, query_string: str):
        wants_json = (
            "/pbxcore/" in path or "/api/" in path
            or self.headers.get("X-Requested-With") == "XMLHttpRequest"
            or "application/json" in (self.headers.get("Accept") or "").lower()
        )
        match = re.match(r"^/mikopbx-web/(\d+)(?:/(.*))?$", path)
        if not match:
            return self._web_error(404, "Некорректный адрес веб-прокси MikoPBX.", wants_json)
        sid = int(match.group(1))
        rest = match.group(2) or ""
        if any(part == ".." for part in rest.split("/")) or "\\" in rest:
            return self._web_error(400, "Недопустимый путь в веб-прокси MikoPBX.", wants_json)
        if not rest and not path.endswith("/"):
            location = _web_prefix(sid) + (("?" + query_string) if query_string else "")
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        con = db.connect()
        try:
            sess = self._auth(con)
            server = _accessible_server(con, sess["user"], sid)
            token_hash = sess["session"]["token_hash"]
        except ApiError as exc:
            self._web_error(exc.status, exc.message, wants_json)
            return
        finally:
            con.close()

        origin_header = self.headers.get("Origin")
        if origin_header:
            origin_host = urllib.parse.urlsplit(origin_header).netloc
            allowed_hosts = {self.headers.get("Host", ""), urllib.parse.urlsplit(config.PUBLIC_URL).netloc}
            if origin_host not in allowed_hosts:
                return self._web_error(403, "Запрос к веб-интерфейсу MikoPBX отклонён: недопустимый Origin.", wants_json)

        web_url = server["web_url"] or server["base_url"]
        parsed = urllib.parse.urlsplit(str(web_url))
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return self._web_error(409, "Для этого сервера не настроен корректный веб-адрес MikoPBX.", wants_json)

        prefix = _web_prefix(sid)
        base_path = parsed.path.rstrip("/")
        relative = rest.lstrip("/")
        target_path = (base_path + "/" + relative) if relative else (base_path + "/")
        if query_string:
            target_path += "?" + query_string

        body = None
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            body = self.rfile.read(length) if length > 0 else b""

        skip_request = {
            "host", "cookie", "content-length", "accept-encoding", "origin", "referer", "connection",
            "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding",
            "upgrade", "x-forwarded-for", "x-forwarded-proto", "x-forwarded-host", "x-forwarded-port", "x-real-ip",
        }
        out_headers = {key: value for key, value in self.headers.items() if key.lower() not in skip_request}
        out_headers["Host"] = parsed.netloc
        out_headers["Accept-Encoding"] = "identity"
        out_headers["Connection"] = "keep-alive"
        out_headers["Origin"] = f"{parsed.scheme}://{parsed.netloc}"
        out_headers["Referer"] = f"{parsed.scheme}://{parsed.netloc}{base_path}/"
        cookie = _web_cookie_header(token_hash, sid)
        if cookie:
            out_headers["Cookie"] = cookie
        if body is not None:
            out_headers["Content-Length"] = str(len(body))

        pool_key = _web_pool_key(parsed, bool(server["verify_tls"]))
        conn = None
        for attempt in range(2):
            reused = False
            conn = _web_take_connection(pool_key)
            if conn is not None:
                reused = True
            else:
                conn = _web_make_connection(parsed, bool(server["verify_tls"]))
            try:
                conn.request(method, target_path, body=body, headers=out_headers)
                response = conn.getresponse()
                status = response.status
                response_headers = response.getheaders()
                raw_body = response.read()
                will_close = bool(response.will_close)
                break
            except (http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError) as exc:
                try:
                    conn.close()
                except Exception:
                    pass
                if reused and attempt == 0:
                    continue
                sys.stderr.write(f"MIKOcfg web proxy: сервер #{sid}: {exc}\n")
                return self._web_error(502, "Не удалось подключиться к веб-интерфейсу MikoPBX. Проверьте доступность станции.", wants_json)
            except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
                try:
                    conn.close()
                except Exception:
                    pass
                sys.stderr.write(f"MIKOcfg web proxy: сервер #{sid}: {exc}\n")
                return self._web_error(502, "Не удалось подключиться к веб-интерфейсу MikoPBX. Проверьте доступность станции.", wants_json)
        if conn is None:
            return self._web_error(502, "Не удалось подключиться к веб-интерфейсу MikoPBX.", wants_json)
        if will_close:
            try:
                conn.close()
            except Exception:
                pass
        else:
            _web_return_connection(pool_key, conn)

        set_cookies, content_type, content_encoding = [], "", ""
        for key, value in response_headers:
            low = key.lower()
            if low == "set-cookie":
                set_cookies.append(value)
            elif low == "content-type":
                content_type = value
            elif low == "content-encoding":
                content_encoding = value.lower().strip()
        _web_store_cookies(token_hash, sid, set_cookies)

        decompressed = False
        if content_encoding in ("gzip", "deflate"):
            try:
                raw_body = gzip.decompress(raw_body) if content_encoding == "gzip" else zlib.decompress(raw_body)
                decompressed = True
            except Exception:
                decompressed = False
        content_lower = content_type.lower()
        textual = (
            content_lower.startswith("text/")
            or any(token in content_lower for token in ("javascript", "json", "xml", "svg"))
        )
        origins = [f"http://{parsed.netloc}", f"https://{parsed.netloc}", f"//{parsed.netloc}"]
        if textual and status != 206 and (not content_encoding or decompressed):
            charset = "utf-8"
            charset_match = re.search(r"charset=([\w.-]+)", content_type, re.I)
            if charset_match:
                charset = charset_match.group(1)
            try:
                text = raw_body.decode(charset, "replace")
            except LookupError:
                charset = "utf-8"
                text = raw_body.decode("utf-8", "replace")
            text = _rewrite_web_text(text, prefix, origins)
            if "text/html" in content_lower or "application/xhtml+xml" in content_lower:
                text = _web_inject_visibility_pause(text)
            raw_body = text.encode(charset, "replace")

        skip_response = {
            "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
            "transfer-encoding", "upgrade", "content-length", "set-cookie",
        }
        if decompressed:
            skip_response.add("content-encoding")
        self.send_response(status)
        for key, value in response_headers:
            low = key.lower()
            if low in skip_response:
                continue
            if low == "location":
                value = _rewrite_web_location(value, prefix, origins)
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(raw_body)))
        self.end_headers()
        if method != "HEAD":
            try:
                self.wfile.write(raw_body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _dispatch_api(self, method: str, path: str, query: dict):
        if method in ("GET", "HEAD") and path == "/api/health":
            return self.send_json(200, {"ok": True, "name": APP_NAME, "version": __version__, "time": db.now_iso()})
        if method in ("GET", "HEAD") and path == "/api/meta":
            return self.send_json(200, {"ok": True, "name": APP_NAME, "version": __version__, "public_url": config.PUBLIC_URL})

        con = db.connect()
        try:
            # ── Авторизация ───────────────────────────────────────────────
            if method == "POST" and path == "/api/auth/login":
                data = self._json_body()
                login = str(data.get("login") or "").strip().lower()
                password = str(data.get("password") or "")
                if not login or not password:
                    raise ApiError(400, "Укажите логин (или email) и пароль.")
                key = f"{self._ip()}|{login}"
                now_ts = datetime.now(timezone.utc).timestamp()
                attempts = [t for t in LOGIN_FAILURES.get(key, []) if now_ts - t < 600]
                if len(attempts) >= 8:
                    raise ApiError(429, "Слишком много попыток входа. Повторите через 10 минут.")
                row = con.execute("SELECT * FROM users WHERE lower(username)=? OR lower(email)=?", (login, login)).fetchone()
                if not row or not security.verify_password(password, row["password_hash"]):
                    attempts.append(now_ts)
                    LOGIN_FAILURES[key] = attempts
                    raise ApiError(401, "Неверный логин или пароль.")
                if not row["is_active"]:
                    raise ApiError(403, "Учётная запись отключена администратором.")
                LOGIN_FAILURES.pop(key, None)
                token, csrf = self._create_session(con, row["id"])
                con.execute("UPDATE users SET last_login_at=?, updated_at=? WHERE id=?", (db.now_iso(), db.now_iso(), row["id"]))
                db.audit(con, row["id"], "login", "", self._ip())
                con.commit()
                fresh = con.execute("SELECT * FROM users WHERE id=?", (row["id"],)).fetchone()
                return self.send_json(200, {"ok": True, "user": _user_public(fresh, con), "csrfToken": csrf, "version": __version__}, [self._pending_cookie])

            if method == "POST" and path == "/api/auth/logout":
                sess = self._auth(con, csrf=True)
                _web_clear_session(sess["session"]["token_hash"])
                con.execute("DELETE FROM sessions WHERE token_hash=?", (sess["session"]["token_hash"],))
                con.commit()
                return self.send_json(200, {"ok": True}, [self._session_cookie_header("", 0)])

            if method in ("GET", "HEAD") and path == "/api/auth/me":
                sess = self._auth(con)
                return self.send_json(200, self._auth_me_payload(con, sess))

            if method == "PUT" and path == "/api/auth/profile":
                sess = self._auth(con, csrf=True)
                data = self._json_body()
                full_name = str(data.get("full_name") or "").strip()[:120]
                email = str(data.get("email") or "").strip().lower()
                if not _email_ok(email):
                    raise ApiError(422, "Укажите корректный email.")
                other = con.execute("SELECT id FROM users WHERE lower(email)=? AND id<>?", (email, sess["user"]["id"])).fetchone()
                if other:
                    raise ApiError(409, "Этот email уже используется другим пользователем.")
                con.execute("UPDATE users SET full_name=?, email=?, updated_at=? WHERE id=?", (full_name, email, db.now_iso(), sess["user"]["id"]))
                db.audit(con, sess["user"]["id"], "profile.update", "", self._ip())
                con.commit()
                row = con.execute("SELECT * FROM users WHERE id=?", (sess["user"]["id"],)).fetchone()
                return self.send_json(200, {"ok": True, "user": _user_public(row, con)})

            if method == "POST" and path == "/api/auth/change-password":
                sess = self._auth(con, csrf=True)
                data = self._json_body()
                current = str(data.get("current_password") or "")
                new = str(data.get("new_password") or "")
                row = con.execute("SELECT * FROM users WHERE id=?", (sess["user"]["id"],)).fetchone()
                if not security.verify_password(current, row["password_hash"]):
                    raise ApiError(403, "Текущий пароль указан неверно.")
                err = security.validate_password(new)
                if err:
                    raise ApiError(422, err)
                if security.verify_password(new, row["password_hash"]):
                    raise ApiError(422, "Новый пароль должен отличаться от текущего.")
                con.execute("UPDATE users SET password_hash=?, updated_at=? WHERE id=?", (security.hash_password(new), db.now_iso(), row["id"]))
                con.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (row["id"], sess["session"]["token_hash"]))
                new_csrf = security.new_token(24)
                con.execute("UPDATE sessions SET csrf_token=? WHERE token_hash=?", (new_csrf, sess["session"]["token_hash"]))
                db.audit(con, row["id"], "password.change", "", self._ip())
                con.commit()
                return self.send_json(200, {"ok": True, "csrfToken": new_csrf, "message": "Пароль изменён. Остальные сессии завершены."})

            # ── Конфигурации ──────────────────────────────────────────────
            if path == "/api/configs" and method in ("GET", "HEAD"):
                sess = self._auth(con)
                rows = con.execute(
                    "SELECT * FROM configs WHERE owner_id=? ORDER BY is_default DESC, updated_at DESC, id DESC",
                    (sess["user"]["id"],),
                ).fetchall()
                user_row = con.execute("SELECT * FROM users WHERE id=?", (sess["user"]["id"],)).fetchone()
                return self.send_json(200, {"ok": True, "items": [_config_item(r) for r in rows],
                                            "used": len(rows), "limit": _cfg_limit(con, user_row), "default_limit": db.get_config_copy_limit(con)})

            if path == "/api/configs" and method == "POST":
                sess = self._auth(con, csrf=True)
                data = self._json_body()
                cfg = self._create_config(con, sess["user"], data)
                return self.send_json(201, {"ok": True, "item": cfg})

            m = re.fullmatch(r"/api/configs/(\d+)", path)
            if m:
                cid = int(m.group(1))
                if method in ("GET", "HEAD"):
                    sess = self._auth(con)
                    return self.send_json(200, {"ok": True, "item": _config_item(_config_row(con, cid, sess["user"]["id"]), with_graph=True)})
                if method == "PUT":
                    sess = self._auth(con, csrf=True)
                    data = self._json_body()
                    row = _config_row(con, cid, sess["user"]["id"])
                    name = str(data.get("name") if data.get("name") is not None else row["name"]).strip()[:120]
                    description = str(data.get("description") if data.get("description") is not None else row["description"]).strip()[:1000]
                    if not name:
                        raise ApiError(422, "Укажите название конфигурации.")
                    graph = validate_graph(data.get("graph", _safe_json_loads(row["graph_json"], {})))
                    plan = mikopbx.build_plan(graph, cid, name, extension_start=_extension_start(con))
                    # Сохраняем предыдущую версию (до 10 последних).
                    con.execute("INSERT INTO config_versions(config_id, revision, graph_json, created_at) VALUES(?,?,?,?)",
                                (cid, row["revision"], row["graph_json"], db.now_iso()))
                    con.execute("DELETE FROM config_versions WHERE config_id=? AND id NOT IN (SELECT id FROM config_versions WHERE config_id=? ORDER BY revision DESC, id DESC LIMIT 10)", (cid, cid))
                    con.execute("UPDATE configs SET name=?, description=?, graph_json=?, payload_json=?, revision=revision+1, updated_at=? WHERE id=?",
                                (name, description, _json_dump(graph), _json_dump(plan), db.now_iso(), cid))
                    if data.get("is_default") is not None:
                        _set_default_config(con, sess["user"]["id"], cid, _bool_value(data.get("is_default")))
                    db.audit(con, sess["user"]["id"], "config.update", f"#{cid} {name}", self._ip())
                    con.commit()
                    notifications.notify("config.saved", f"Пользователь {sess['user']['username']} обновил конфигурацию «{name}» (ID {cid}, ревизия {row['revision'] + 1}).",
                                         {"config_id": cid, "name": name, "revision": row["revision"] + 1, "username": sess["user"]["username"]})
                    return self.send_json(200, {"ok": True, "item": _config_item(con.execute("SELECT * FROM configs WHERE id=?", (cid,)).fetchone(), with_graph=True)})
                if method == "DELETE":
                    sess = self._auth(con, csrf=True)
                    row = _config_row(con, cid, sess["user"]["id"])
                    was_default = bool(row["is_default"])
                    con.execute("DELETE FROM configs WHERE id=?", (cid,))
                    if was_default:
                        nxt = con.execute(
                            "SELECT id FROM configs WHERE owner_id=? ORDER BY updated_at DESC, id DESC LIMIT 1",
                            (sess["user"]["id"],),
                        ).fetchone()
                        if nxt:
                            _set_default_config(con, sess["user"]["id"], nxt["id"], True)
                    db.audit(con, sess["user"]["id"], "config.delete", f"#{cid}", self._ip())
                    con.commit()
                    return self.send_json(200, {"ok": True})

            m = re.fullmatch(r"/api/configs/(\d+)/default", path)
            if m and method in ("PUT", "POST"):
                sess = self._auth(con, csrf=True)
                cid = int(m.group(1))
                _config_row(con, cid, sess["user"]["id"])
                data = self._json_body()
                desired = _bool_value(data.get("is_default", True))
                _set_default_config(con, sess["user"]["id"], cid, desired)
                db.audit(con, sess["user"]["id"], "config.default" if desired else "config.default.clear",
                         f"#{cid}", self._ip())
                con.commit()
                row = con.execute("SELECT * FROM configs WHERE id=?", (cid,)).fetchone()
                return self.send_json(200, {"ok": True, "item": _config_item(row, with_graph=True)})

            m = re.fullmatch(r"/api/configs/(\d+)/copy", path)
            if m and method == "POST":
                sess = self._auth(con, csrf=True)
                self._copy_config(con, sess["user"], int(m.group(1)))
                new_row = con.execute("SELECT * FROM configs WHERE owner_id=? ORDER BY id DESC LIMIT 1", (sess["user"]["id"],)).fetchone()
                return self.send_json(201, {"ok": True, "item": _config_item(new_row, with_graph=True)})

            m = re.fullmatch(r"/api/configs/(\d+)/exchange-plan", path)
            if m and method in ("GET", "HEAD"):
                sess = self._auth(con)
                row = _config_row(con, int(m.group(1)), sess["user"]["id"])
                graph = _safe_json_loads(row["graph_json"], {})
                base = _default_baseline(con)
                meta = _safe_json_loads(base["meta_json"], {}) if base else {}
                plan = mikopbx.build_plan(graph, row["id"], row["name"], baseline_meta=meta, extension_start=_extension_start(con))
                return self.send_json(200, {"ok": True, "plan": plan, "baseline": _public_baseline(base) if base else None})

            m = re.fullmatch(r"/api/configs/(\d+)/export-mikopbx", path)
            if m and method in ("GET", "HEAD"):
                sess = self._auth(con)
                row = _config_row(con, int(m.group(1)), sess["user"]["id"])
                base = self._select_export_baseline(con, sess["user"], query)
                if not base:
                    raise ApiError(409, "Базовый образец импорта MikoPBX ещё не загружен администратором.")
                meta = _safe_json_loads(base["meta_json"], {})
                graph = _safe_json_loads(row["graph_json"], {})
                plan = mikopbx.build_plan(graph, row["id"], row["name"], baseline_meta=meta, extension_start=_extension_start(con))
                try:
                    tar_bytes, filename, stats = mikopbx.generate_mikopbx_backup(base["sql_text"], plan, row["id"], row["name"])
                except ValueError as exc:
                    raise ApiError(422, str(exc))
                _log_exchange(con, sess["user"]["id"], row["id"], None, "export_backup", "ok", f"{filename}; {stats}")
                db.audit(con, sess["user"]["id"], "mikopbx.export", f"#{row['id']} baseline={base['id']}", self._ip())
                con.commit()
                notifications.notify("config.exported", f"Пользователь {sess['user']['username']} сформировал файл импорта MikoPBX для «{row['name']}» ({stats.get('ivr_menus', 0)} IVR, {stats.get('call_queues', 0)} очередей).",
                                     {"config_id": row["id"], "name": row["name"], "stats": stats, "username": sess["user"]["username"]})
                return self.send_bytes(200, tar_bytes, "application/x-tar", filename)

            m = re.fullmatch(r"/api/configs/(\d+)/apply/(\d+)", path)
            if m and method == "POST":
                sess = self._auth(con, admin=True, csrf=True)
                return self._apply_config(con, sess["user"], int(m.group(1)), int(m.group(2)))

            # ── Серверы MikoPBX для пользователя ──────────────────────────
            if path == "/api/servers" and method in ("GET", "HEAD"):
                sess = self._auth(con)
                if sess["user"]["role"] == "admin":
                    rows = con.execute("SELECT * FROM mikopbx_servers ORDER BY name, id").fetchall()
                else:
                    rows = con.execute("SELECT s.* FROM mikopbx_servers s JOIN user_servers us ON us.server_id=s.id WHERE us.user_id=? ORDER BY s.name, s.id", (sess["user"]["id"],)).fetchall()
                assigned_ids = {
                    r[0] for r in con.execute(
                        "SELECT server_id FROM user_servers WHERE user_id=?", (sess["user"]["id"],)
                    ).fetchall()
                }
                items = []
                for row in rows:
                    item = _server_public(row)
                    item["assigned"] = row["id"] in assigned_ids
                    items.append(item)
                return self.send_json(200, {"ok": True, "items": items})

            m = re.fullmatch(r"/api/servers/(\d+)/test", path)
            if m and method == "POST":
                sess = self._auth(con, csrf=True)
                row = _accessible_server(con, sess["user"], int(m.group(1)))
                client = _make_client(row)
                result = client.test_connection()
                _log_exchange(con, sess["user"]["id"], None, row["id"], "test_connection", "ok" if result.get("ok") else "error", result.get("error", ""))
                con.commit()
                return self.send_json(200, {"ok": bool(result.get("ok")), "result": result})

            m = re.fullmatch(r"/api/servers/(\d+)/pull", path)
            if m and method == "POST":
                sess = self._auth(con, csrf=True)
                row = _accessible_server(con, sess["user"], int(m.group(1)))
                user_row = con.execute("SELECT * FROM users WHERE id=?", (sess["user"]["id"],)).fetchone()
                if con.execute("SELECT COUNT(*) FROM configs WHERE owner_id=?", (user_row["id"],)).fetchone()[0] >= _cfg_limit(con, user_row):
                    raise ApiError(409, f"Достигнут лимит копий конфигураций ({_cfg_limit(con, user_row)}). Увеличьте лимит в администрировании или удалите лишние конфигурации.")
                client = _make_client(row)
                try:
                    graph, info = mikopbx.pull_graph_from_mikopbx(client)
                except mikopbx.MikoPBXError as exc:
                    _log_exchange(con, sess["user"]["id"], None, row["id"], "pull", "error", str(exc)); con.commit()
                    raise ApiError(502, f"Не удалось получить настройки из MikoPBX: {exc}")
                name = f"Импорт из {row['name']} · {datetime.now().strftime('%d.%m.%Y %H:%M')}"[:120]
                cfg = self._create_config(con, sess["user"], {"name": name, "description": "Автоматически импортировано из MikoPBX " + row["base_url"], "graph": graph}, event="config.imported")
                _log_exchange(con, sess["user"]["id"], cfg["id"], row["id"], "pull", "ok", _json_dump(info))
                con.commit()
                return self.send_json(201, {"ok": True, "item": cfg, "info": info})

            # ── Журнал звонков и записи MikoPBX ───────────────────────────
            if path == "/api/calls" and method in ("GET", "HEAD"):
                return self._calls_list(con, query)

            if path == "/api/calls/recording" and method in ("GET", "HEAD"):
                return self._call_recording(con, query, method)

            if path == "/api/calls/report" and method == "POST":
                return self._calls_report(con, self._json_body())

            if path == "/api/calls/schedule" and method in ("GET", "HEAD"):
                return self._report_schedule_get(con)

            if path == "/api/calls/schedule" and method == "PUT":
                return self._report_schedule_put(con, self._json_body())

            # ── Администрирование ─────────────────────────────────────────
            if path == "/api/admin/users" and method in ("GET", "HEAD"):
                self._auth(con, admin=True)
                rows = con.execute("SELECT * FROM users ORDER BY id").fetchall()
                items = []
                for r in rows:
                    u = _user_public(r, con); u["config_limit"] = _cfg_limit(con, r); items.append(u)
                return self.send_json(200, {"ok": True, "items": items, "global_limit": db.get_config_copy_limit(con)})

            if path == "/api/admin/users" and method == "POST":
                self._auth(con, admin=True, csrf=True)
                return self._admin_create_user(con, self._json_body())

            m = re.fullmatch(r"/api/admin/users/(\d+)", path)
            if m:
                uid = int(m.group(1))
                if method in ("PUT", "PATCH"):
                    sess = self._auth(con, admin=True, csrf=True)
                    return self._admin_update_user(con, sess["user"], uid, self._json_body())
                if method == "DELETE":
                    sess = self._auth(con, admin=True, csrf=True)
                    target = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
                    if not target:
                        raise ApiError(404, "Пользователь не найден.")
                    if uid == sess["user"]["id"]:
                        raise ApiError(409, "Нельзя удалить собственную учётную запись.")
                    if target["role"] == "admin" and target["is_active"]:
                        admins = con.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1 AND id<>?", (uid,)).fetchone()[0]
                        if admins < 1:
                            raise ApiError(409, "Нельзя удалить последнего активного администратора.")
                    con.execute("DELETE FROM users WHERE id=?", (uid,))
                    db.audit(con, sess["user"]["id"], "user.delete", f"user #{uid} {target['username']}", self._ip())
                    con.commit()
                    return self.send_json(200, {"ok": True})

            if path == "/api/admin/servers" and method in ("GET", "HEAD"):
                self._auth(con, admin=True)
                rows = con.execute("SELECT * FROM mikopbx_servers ORDER BY id").fetchall()
                return self.send_json(200, {"ok": True, "items": [_server_public(r, con) for r in rows]})

            if path == "/api/admin/servers" and method == "POST":
                self._auth(con, admin=True, csrf=True)
                return self._admin_create_server(con, self._json_body())

            m = re.fullmatch(r"/api/admin/servers/(\d+)", path)
            if m:
                sid = int(m.group(1))
                if method in ("PUT", "PATCH"):
                    self._auth(con, admin=True, csrf=True)
                    return self._admin_update_server(con, sid, self._json_body())
                if method == "DELETE":
                    self._auth(con, admin=True, csrf=True)
                    row = con.execute("SELECT * FROM mikopbx_servers WHERE id=?", (sid,)).fetchone()
                    if not row:
                        raise ApiError(404, "Сервер MikoPBX не найден.")
                    con.execute("DELETE FROM mikopbx_servers WHERE id=?", (sid,))
                    con.commit()
                    _web_clear_server(sid)
                    return self.send_json(200, {"ok": True})

            m = re.fullmatch(r"/api/admin/servers/(\d+)/test", path)
            if m and method == "POST":
                self._auth(con, admin=True, csrf=True)
                row = con.execute("SELECT * FROM mikopbx_servers WHERE id=?", (int(m.group(1)),)).fetchone()
                if not row:
                    raise ApiError(404, "Сервер MikoPBX не найден.")
                result = _make_client(row).test_connection()
                return self.send_json(200, {"ok": bool(result.get("ok")), "result": result})

            if path == "/api/admin/settings" and method in ("GET", "HEAD"):
                self._auth(con, admin=True)
                return self._send_settings(con)

            if path == "/api/admin/settings" and method == "PUT":
                sess = self._auth(con, admin=True, csrf=True)
                data = self._json_body()
                if "config_copy_limit" in data:
                    try:
                        limit = int(data["config_copy_limit"])
                    except Exception:
                        raise ApiError(422, "Лимит копий должен быть целым числом.")
                    if not 1 <= limit <= 100:
                        raise ApiError(422, "Лимит копий должен быть от 1 до 100.")
                    db.set_setting(con, "config_copy_limit", limit)
                if "mikopbx_extension_start" in data:
                    try:
                        start = int(data["mikopbx_extension_start"])
                    except Exception:
                        raise ApiError(422, "Начальный внутренний номер должен быть числом.")
                    if not 100 <= start <= 99999:
                        raise ApiError(422, "Начальный внутренний номер должен быть от 100 до 99999.")
                    db.set_setting(con, "mikopbx_extension_start", start)
                if "notifications" in data:
                    try:
                        notifications.save_notification_config(con, data["notifications"])
                    except ValueError as exc:
                        raise ApiError(422, str(exc))
                if "call_reports" in data:
                    try:
                        notifications.save_call_report_settings(con, data["call_reports"])
                    except ValueError as exc:
                        raise ApiError(422, str(exc))
                db.audit(con, sess["user"]["id"], "settings.update", "", self._ip())
                con.commit()
                return self._send_settings(con)

            if path == "/api/admin/notifications/test" and method == "POST":
                self._auth(con, admin=True, csrf=True)
                data = self._json_body()
                try:
                    result = notifications.test_channel(str(data.get("channel") or ""))
                except ValueError as exc:
                    raise ApiError(422, str(exc))
                return self.send_json(200, {"ok": bool(result["ok"]), "result": result})

            if path == "/api/admin/baselines" and method in ("GET", "HEAD"):
                self._auth(con, admin=True)
                rows = con.execute("SELECT * FROM baselines ORDER BY is_default DESC, id DESC").fetchall()
                return self.send_json(200, {"ok": True, "items": [_public_baseline(r) for r in rows]})

            if path == "/api/admin/baselines" and method == "POST":
                self._auth(con, admin=True, csrf=True)
                return self._upload_baseline(con)

            m = re.fullmatch(r"/api/admin/baselines/(\d+)/open", path)
            if m and method == "POST":
                return self._open_baseline(con, int(m.group(1)))

            m = re.fullmatch(r"/api/admin/baselines/(\d+)", path)
            if m and method == "DELETE":
                self._auth(con, admin=True, csrf=True)
                bid = int(m.group(1))
                row = con.execute("SELECT * FROM baselines WHERE id=?", (bid,)).fetchone()
                if not row:
                    raise ApiError(404, "Базовый образец не найден.")
                was_default = bool(row["is_default"])
                con.execute("DELETE FROM baselines WHERE id=?", (bid,))
                if was_default:
                    nxt = con.execute("SELECT id FROM baselines ORDER BY id DESC LIMIT 1").fetchone()
                    if nxt:
                        con.execute("UPDATE baselines SET is_default=1 WHERE id=?", (nxt["id"],))
                con.commit()
                return self.send_json(200, {"ok": True})

            m = re.fullmatch(r"/api/admin/baselines/(\d+)/default", path)
            if m and method == "PUT":
                self._auth(con, admin=True, csrf=True)
                bid = int(m.group(1))
                if not con.execute("SELECT 1 FROM baselines WHERE id=?", (bid,)).fetchone():
                    raise ApiError(404, "Базовый образец не найден.")
                con.execute("UPDATE baselines SET is_default=CASE WHEN id=? THEN 1 ELSE 0 END", (bid,))
                con.commit()
                return self.send_json(200, {"ok": True})

            raise ApiError(404, "Метод API не найден.")
        finally:
            con.close()

    # ── вспомогательные операции API ─────────────────────────────────────────
    def _calls_server(self, con, user, query: dict):
        raw_sid = _query_value(query, "server_id")
        if not raw_sid:
            raise ApiError(422, "Укажите сервер MikoPBX (server_id).")
        if not raw_sid.isdigit():
            raise ApiError(422, "Некорректный идентификатор сервера MikoPBX.")
        return _accessible_server(con, user, int(raw_sid), require_assigned=True)

    def _calls_list(self, con, query: dict):
        sess = self._auth(con)
        server = self._calls_server(con, sess["user"], query)
        try:
            filters = calls.parse_filters(query)
        except ValueError as exc:
            raise ApiError(422, str(exc))
        client = _make_client(server)
        try:
            data = client.list_calls(calls.to_mikopbx_params(filters))
        except mikopbx.MikoPBXError as exc:
            raise _miko_api_error(exc, "Не удалось получить журнал звонков MikoPBX")

        pagination = data.get("pagination") if isinstance(data.get("pagination"), dict) else {}
        try:
            total = int(pagination.get("total") or 0)
        except (TypeError, ValueError):
            total = 0
        items = calls.sanitize_records(data)
        summary = None
        summary_error = ""
        if calls.parse_flag(_query_value(query, "summary"), False):
            try:
                summary = calls.summarize_calls(
                    client, filters,
                    first_page=data if filters["offset"] == 0 else None,
                    total=total,
                )
            except mikopbx.MikoPBXError as exc:
                # Журнал уже получен — не скрываем его из-за сбоя необязательной сводки.
                summary_error = str(exc)
        payload = {
            "ok": True,
            "server": {"id": server["id"], "name": server["name"]},
            "items": items,
            "pagination": {
                "total": total,
                "limit": filters["limit"],
                "offset": filters["offset"],
                "hasMore": filters["offset"] + filters["limit"] < total,
            },
            "filters": calls.public_filters(filters),
            "report": {
                "enabled": notifications.call_reports_enabled(con),
                "smtp_ready": notifications.call_report_smtp_ready(con),
                "available": notifications.call_reports_enabled(con) and notifications.call_report_smtp_ready(con),
                "recipient": sess["user"].get("email") or "",
            },
        }
        if summary is not None:
            payload["summary"] = summary
        if summary_error:
            payload["summary_error"] = summary_error
        return self.send_json(200, payload)

    def _call_recording(self, con, query: dict, method: str):
        sess = self._auth(con)
        server = self._calls_server(con, sess["user"], query)
        raw_id = _query_value(query, "id")
        if not raw_id or not raw_id.isdigit():
            raise ApiError(422, "Укажите корректный ID записи звонка.")
        download = calls.parse_flag(_query_value(query, "download"), False)
        client = _make_client(server)
        try:
            record = client.get_call(raw_id)
        except mikopbx.MikoPBXError as exc:
            raise _miko_api_error(exc, "Не удалось получить запись звонка", not_found="Звонок не найден в журнале MikoPBX.")

        playback_url = str(record.get("playback_url") or "")
        download_url = str(record.get("download_url") or "")
        use_download_url = bool(download and download_url)
        url = download_url if use_download_url else playback_url
        if not url:
            url = download_url or playback_url
        if not url:
            raise ApiError(404, "У этого звонка нет записи.")
        try:
            raw, content_type = client.fetch_call_recording(url, download=use_download_url)
        except mikopbx.MikoPBXError as exc:
            raise _miko_api_error(exc, "Не удалось получить запись звонка")
        if "json" in content_type.lower() or raw[:1] == b"{":
            raise ApiError(502, "MikoPBX вернул ошибку вместо аудиозаписи.")

        ext = os.path.splitext(os.path.basename(str(record.get("recordingfile") or "")))[1].lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,8}", ext):
            ext = mimetypes.guess_extension(content_type) or ".webm"
        if not content_type.startswith("audio/"):
            content_type = mimetypes.guess_type("recording" + ext)[0] or "audio/webm"
        filename = f"call-{raw_id}{ext}"
        return self._send_recording(method, raw, content_type, filename, download)

    def _calls_report(self, con, data: dict):
        sess = self._auth(con, csrf=True)
        raw_sid = str(data.get("server_id") or "").strip()
        if not raw_sid:
            raise ApiError(422, "Укажите сервер MikoPBX (server_id).")
        if not raw_sid.isdigit():
            raise ApiError(422, "Некорректный идентификатор сервера MikoPBX.")
        server = _accessible_server(con, sess["user"], int(raw_sid), require_assigned=True)
        result = _send_call_report(con, sess["user"], server, data, ip=self._ip())
        return self.send_json(200, result)

    def _report_schedule_get(self, con):
        sess = self._auth(con)
        user_row = con.execute("SELECT * FROM users WHERE id=?", (sess["user"]["id"],)).fetchone()
        return self.send_json(200, _report_schedule_payload(con, user_row))

    def _report_schedule_put(self, con, data: dict):
        sess = self._auth(con, csrf=True)
        user_row = con.execute("SELECT * FROM users WHERE id=?", (sess["user"]["id"],)).fetchone()
        _save_report_schedule(con, user_row, data, self._ip())
        user_row = con.execute("SELECT * FROM users WHERE id=?", (sess["user"]["id"],)).fetchone()
        return self.send_json(200, _report_schedule_payload(con, user_row))

    def _send_recording(self, method: str, raw: bytes, content_type: str, filename: str, download: bool):
        total = len(raw)
        status = 200
        body = raw
        disposition = "attachment" if download else "inline"
        headers = [
            ("Accept-Ranges", "bytes"),
            ("Content-Disposition", f'{disposition}; filename="{filename}"'),
        ]
        range_header = self.headers.get("Range", "").strip()
        if range_header and total:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header)
            if m and (m.group(1) or m.group(2)):
                if not m.group(1):
                    suffix = int(m.group(2))
                    start, end = max(0, total - suffix), total - 1
                else:
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else total - 1
                if start > end or start >= total:
                    self._headers(416, "application/octet-stream", 0, [("Content-Range", f"bytes */{total}")])
                    return
                end = min(end, total - 1)
                body = raw[start:end + 1]
                status = 206
                headers.append(("Content-Range", f"bytes {start}-{end}/{total}"))
        self._headers(status, content_type, len(body), headers)
        if method != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _create_config(self, con, user, data: dict, event="config.saved") -> dict:
        name = str(data.get("name") or "").strip()[:120]
        if not name:
            raise ApiError(422, "Укажите название конфигурации.")
        description = str(data.get("description") or "").strip()[:1000]
        graph = validate_graph(data.get("graph"))
        user_row = con.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
        limit = _cfg_limit(con, user_row)
        used = con.execute("SELECT COUNT(*) FROM configs WHERE owner_id=?", (user["id"],)).fetchone()[0]
        if used >= limit:
            raise ApiError(409, f"Достигнут лимит копий конфигураций ({limit}). Увеличьте лимит в администрировании или удалите лишние конфигурации.")
        now = db.now_iso()
        cur = con.execute("INSERT INTO configs(owner_id, name, description, graph_json, payload_json, revision, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
                          (user["id"], name, description, _json_dump(graph), "{}", 1, now, now))
        cid = cur.lastrowid
        plan = mikopbx.build_plan(graph, cid, name, extension_start=_extension_start(con))
        con.execute("UPDATE configs SET payload_json=? WHERE id=?", (_json_dump(plan), cid))
        if _bool_value(data.get("is_default")) or not con.execute(
            "SELECT 1 FROM configs WHERE owner_id=? AND is_default=1", (user["id"],)
        ).fetchone():
            _set_default_config(con, user["id"], cid, True)
        db.audit(con, user["id"], event, f"#{cid} {name}", self._ip())
        con.commit()
        row = con.execute("SELECT * FROM configs WHERE id=?", (cid,)).fetchone()
        item = _config_item(row, with_graph=True)
        messages = {
            "config.saved": f"Пользователь {user['username']} сохранил конфигурацию «{name}» (ID {cid}).",
            "config.imported": f"Пользователь {user['username']} импортировал конфигурацию «{name}» из MikoPBX (ID {cid}).",
        }
        notifications.notify(event, messages.get(event, f"Создана конфигурация «{name}» (ID {cid})."),
                             {"config_id": cid, "name": name, "blocks": item["blocks"], "edges": item["edges"], "username": user["username"]})
        return item

    def _copy_config(self, con, user, cid: int) -> None:
        row = _config_row(con, cid, user["id"])
        user_row = con.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
        limit = _cfg_limit(con, user_row)
        used = con.execute("SELECT COUNT(*) FROM configs WHERE owner_id=?", (user["id"],)).fetchone()[0]
        if used >= limit:
            raise ApiError(409, f"Достигнут лимит копий конфигураций ({limit}). Увеличьте лимит в администрировании или удалите лишние конфигурации.")
        base = f"{row['name']} (копия)"[:112]
        name, k = base, 2
        while con.execute("SELECT 1 FROM configs WHERE owner_id=? AND name=?", (user["id"], name)).fetchone():
            name = f"{base} {k}"[:120]; k += 1
        now = db.now_iso()
        cur = con.execute("INSERT INTO configs(owner_id, name, description, graph_json, payload_json, revision, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
                          (user["id"], name, row["description"], row["graph_json"], row["payload_json"], 1, now, now))
        new_id = cur.lastrowid
        if not con.execute("SELECT 1 FROM configs WHERE owner_id=? AND is_default=1", (user["id"],)).fetchone():
            _set_default_config(con, user["id"], new_id, True)
        db.audit(con, user["id"], "config.copy", f"#{cid} -> #{new_id}", self._ip())
        con.commit()
        notifications.notify("config.copied", f"Пользователь {user['username']} создал копию конфигурации «{row['name']}»: «{name}» (ID {new_id}).",
                             {"config_id": new_id, "source_id": cid, "name": name, "username": user["username"]})

    def _select_export_baseline(self, con, user, query):
        bid = (query.get("baseline_id") or [None])[0]
        if bid:
            if user["role"] != "admin":
                raise ApiError(403, "Выбор базового образца доступен только администратору.")
            if not str(bid).isdigit():
                raise ApiError(422, "Некорректный baseline_id.")
            return con.execute("SELECT * FROM baselines WHERE id=?", (int(bid),)).fetchone()
        return _default_baseline(con)

    def _apply_config(self, con, user, cid: int, sid: int):
        if user.get("role") != "admin":
            raise ApiError(403, "Применение схем к MikoPBX доступно только администратору.")
        row = _config_row(con, cid, user["id"])
        server = _accessible_server(con, user, sid)
        graph = _safe_json_loads(row["graph_json"], {})
        client = _make_client(server)
        reserved = set()
        try:
            for x in client.list_extensions():
                if isinstance(x, dict) and x.get("number"):
                    reserved.add(str(x["number"]))
        except mikopbx.MikoPBXError:
            pass
        plan = mikopbx.build_plan(graph, row["id"], row["name"], reserved_extensions=reserved, extension_start=_extension_start(con))
        summary = mikopbx.push_plan(client, plan)
        total = summary["created"] + summary["updated"] + summary["failed"]
        status = "ok" if summary["failed"] == 0 else ("partial" if summary["created"] + summary["updated"] > 0 else "error")
        _log_exchange(con, user["id"], cid, sid, "apply", status, _json_dump(summary)[:900])
        db.audit(con, user["id"], "mikopbx.apply", f"config #{cid} server #{sid} {status}", self._ip())
        con.commit()
        notifications.notify("config.applied", f"Пользователь {user['username']} применил «{row['name']}» к MikoPBX «{server['name']}»: создано {summary['created']}, обновлено {summary['updated']}, ошибок {summary['failed']}.",
                             {"config_id": cid, "server_id": sid, "name": row["name"], "summary": {k: summary[k] for k in ("created", "updated", "failed")}, "username": user["username"]})
        return self.send_json(200 if status != "error" else 502, {"ok": status != "error", "status": status, "summary": summary,
                                                                   "plan_warnings": plan.get("warnings", []), "message": "Обмен завершён." if status == "ok" else ("Обмен выполнен частично." if status == "partial" else "MikoPBX отклонил все операции.")})

    def _send_settings(self, con):
        return self.send_json(200, {
            "ok": True, "config_copy_limit": db.get_config_copy_limit(con), "mikopbx_extension_start": _extension_start(con),
            "notifications": notifications.public_notification_config(con),
            "call_reports": notifications.public_call_report_settings(con),
            "logs": notifications.recent_logs(con, 25),
            "version": __version__,
        })

    # ── администрирование пользователей ──────────────────────────────────────
    def _server_ids_valid(self, con, ids) -> list[int]:
        if ids is None:
            return []
        if not isinstance(ids, list):
            raise ApiError(422, "Поле server_ids должно быть массивом.")
        out = []
        for x in ids:
            try:
                sid = int(x)
            except Exception:
                raise ApiError(422, "Некорректный идентификатор сервера.")
            if not con.execute("SELECT 1 FROM mikopbx_servers WHERE id=?", (sid,)).fetchone():
                raise ApiError(422, f"Сервер MikoPBX #{sid} не найден.")
            out.append(sid)
        return sorted(set(out))

    def _user_ids_valid(self, con, ids) -> list[int]:
        if ids is None:
            return []
        if not isinstance(ids, list):
            raise ApiError(422, "Поле user_ids должно быть массивом.")
        out = []
        for x in ids:
            try:
                uid = int(x)
            except Exception:
                raise ApiError(422, "Некорректный идентификатор пользователя.")
            if not con.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
                raise ApiError(422, f"Пользователь #{uid} не найден.")
            out.append(uid)
        return sorted(set(out))

    def _admin_create_user(self, con, data: dict):
        sess = self._auth(con, admin=True)
        username = str(data.get("username") or "").strip()
        if not USERNAME_RE.match(username):
            raise ApiError(422, "Логин: 3–32 латинских символа, цифры, точка, дефис или подчёркивание.")
        email = str(data.get("email") or "").strip().lower()
        if not _email_ok(email):
            raise ApiError(422, "Укажите корректный email.")
        full_name = str(data.get("full_name") or "").strip()[:120]
        role = str(data.get("role") or "user")
        if role not in ("admin", "user"):
            raise ApiError(422, "Роль должна быть admin или user.")
        password = str(data.get("password") or "")
        err = security.validate_password(password)
        if err:
            raise ApiError(422, err)
        limit_override = data.get("max_configs")
        if limit_override in ("", None):
            limit_override = None
        else:
            try:
                limit_override = int(limit_override)
            except Exception:
                raise ApiError(422, "Лимит копий пользователя должен быть числом или пустым.")
            if not 1 <= limit_override <= 100:
                raise ApiError(422, "Лимит копий пользователя должен быть от 1 до 100.")
        server_ids = self._server_ids_valid(con, data.get("server_ids", []))
        if con.execute("SELECT 1 FROM users WHERE lower(username)=lower(?)", (username,)).fetchone():
            raise ApiError(409, "Пользователь с таким логином уже существует.")
        if con.execute("SELECT 1 FROM users WHERE lower(email)=lower(?)", (email,)).fetchone():
            raise ApiError(409, "Этот email уже используется.")
        now = db.now_iso()
        cur = con.execute("INSERT INTO users(username,email,full_name,password_hash,role,is_active,max_configs,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                          (username, email, full_name, security.hash_password(password), role, 1, limit_override, now, now))
        uid = cur.lastrowid
        for sid in server_ids:
            con.execute("INSERT OR IGNORE INTO user_servers(user_id, server_id) VALUES(?,?)", (uid, sid))
        db.audit(con, sess["user"]["id"], "user.create", f"#{uid} {username}", self._ip())
        con.commit()
        notifications.notify("user.created", f"Администратор {sess['user']['username']} создал пользователя {username} ({role}).",
                             {"user_id": uid, "username": username, "role": role, "actor": sess["user"]["username"]})
        row = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        u = _user_public(row, con); u["config_limit"] = _cfg_limit(con, row)
        return self.send_json(201, {"ok": True, "item": u})

    def _admin_update_user(self, con, actor, uid: int, data: dict):
        target = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not target:
            raise ApiError(404, "Пользователь не найден.")
        email = str(data.get("email") if data.get("email") is not None else target["email"]).strip().lower()
        if not _email_ok(email):
            raise ApiError(422, "Укажите корректный email.")
        if con.execute("SELECT 1 FROM users WHERE lower(email)=lower(?) AND id<>?", (email, uid)).fetchone():
            raise ApiError(409, "Этот email уже используется.")
        full_name = str(data.get("full_name") if data.get("full_name") is not None else target["full_name"]).strip()[:120]
        role = str(data.get("role") or target["role"])
        if role not in ("admin", "user"):
            raise ApiError(422, "Роль должна быть admin или user.")
        is_active = bool(data.get("is_active", bool(target["is_active"])))
        if uid == actor["id"] and (role != "admin" or not is_active):
            raise ApiError(409, "Нельзя снять роль администратора или отключить собственную учётную запись.")
        if target["role"] == "admin" and target["is_active"] and (role != "admin" or not is_active):
            other_admins = con.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1 AND id<>?", (uid,)).fetchone()[0]
            if other_admins < 1:
                raise ApiError(409, "В системе должен остаться хотя бы один активный администратор.")
        limit = target["max_configs"]
        if "max_configs" in data:
            v = data.get("max_configs")
            if v in ("", None):
                limit = None
            else:
                try:
                    limit = int(v)
                except Exception:
                    raise ApiError(422, "Лимит копий пользователя должен быть числом или пустым.")
                if not 1 <= limit <= 100:
                    raise ApiError(422, "Лимит копий пользователя должен быть от 1 до 100.")
        new_pwd = data.get("password")
        if isinstance(new_pwd, str) and new_pwd:
            err = security.validate_password(new_pwd)
            if err:
                raise ApiError(422, err)
            con.execute("UPDATE users SET password_hash=? WHERE id=?", (security.hash_password(new_pwd), uid))
            if uid != actor["id"]:
                con.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        con.execute("UPDATE users SET email=?, full_name=?, role=?, is_active=?, max_configs=?, updated_at=? WHERE id=?",
                    (email, full_name, role, 1 if is_active else 0, limit, db.now_iso(), uid))
        if "server_ids" in data:
            ids = self._server_ids_valid(con, data.get("server_ids"))
            con.execute("DELETE FROM user_servers WHERE user_id=?", (uid,))
            for sid in ids:
                con.execute("INSERT OR IGNORE INTO user_servers(user_id, server_id) VALUES(?,?)", (uid, sid))
        if not is_active:
            con.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        db.audit(con, actor["id"], "user.update", f"#{uid} {target['username']} role={role} active={is_active}", self._ip())
        con.commit()
        row = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        u = _user_public(row, con); u["config_limit"] = _cfg_limit(con, row)
        return self.send_json(200, {"ok": True, "item": u})

    # ── администрирование серверов MikoPBX ───────────────────────────────────
    def _server_payload(self, con, data: dict, existing=None):
        name = str(data.get("name") if data.get("name") is not None else (existing["name"] if existing else "")).strip()[:120]
        if not name:
            raise ApiError(422, "Укажите название сервера.")
        raw_base = data.get("base_url") if "base_url" in data else (existing["base_url"] if existing else "")
        try:
            base_root, _ = mikopbx.normalize_base_url(str(raw_base))
        except ValueError as exc:
            raise ApiError(422, str(exc))
        raw_web = data.get("web_url") if "web_url" in data else (existing["web_url"] if existing else "")
        if str(raw_web or "").strip():
            try:
                web_url, _ = mikopbx.normalize_base_url(str(raw_web))
            except ValueError as exc:
                raise ApiError(422, "Веб-интерфейс: " + str(exc))
        else:
            web_url = base_root
        verify = bool(data.get("verify_tls", bool(existing["verify_tls"]) if existing else True))
        enabled = bool(data.get("enabled", bool(existing["enabled"]) if existing else True))
        notes = str(data.get("notes") if data.get("notes") is not None else (existing["notes"] if existing else "")).strip()[:1000]
        api_key = data.get("api_key")
        has_existing_key = bool(existing and existing["api_key_enc"])
        if not has_existing_key and not (isinstance(api_key, str) and api_key.strip()):
            raise ApiError(422, "Укажите API-ключ MikoPBX (создаётся в MikoPBX → Система → API-ключи).")
        key_enc = existing["api_key_enc"] if existing else ""
        if isinstance(api_key, str) and api_key.strip():
            key_enc = security.encrypt_secret(api_key.strip())
        user_ids = self._user_ids_valid(con, data.get("user_ids", [])) if "user_ids" in data else None
        return name, base_root, web_url, key_enc, verify, enabled, notes, user_ids

    def _admin_create_server(self, con, data: dict):
        sess = self._auth(con, admin=True)
        name, base_url, web_url, key_enc, verify, enabled, notes, user_ids = self._server_payload(con, data)
        now = db.now_iso()
        cur = con.execute("INSERT INTO mikopbx_servers(name,base_url,web_url,api_key_enc,verify_tls,enabled,notes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                          (name, base_url, web_url, key_enc, 1 if verify else 0, 1 if enabled else 0, notes, now, now))
        sid = cur.lastrowid
        for uid in (user_ids or []):
            if con.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
                con.execute("INSERT OR IGNORE INTO user_servers(user_id, server_id) VALUES(?,?)", (uid, sid))
        db.audit(con, sess["user"]["id"], "server.create", f"#{sid} {name}", self._ip())
        con.commit()
        row = con.execute("SELECT * FROM mikopbx_servers WHERE id=?", (sid,)).fetchone()
        return self.send_json(201, {"ok": True, "item": _server_public(row, con)})

    def _admin_update_server(self, con, sid: int, data: dict):
        sess = self._auth(con, admin=True)
        existing = con.execute("SELECT * FROM mikopbx_servers WHERE id=?", (sid,)).fetchone()
        if not existing:
            raise ApiError(404, "Сервер MikoPBX не найден.")
        name, base_url, web_url, key_enc, verify, enabled, notes, user_ids = self._server_payload(con, data, existing)
        con.execute("UPDATE mikopbx_servers SET name=?, base_url=?, web_url=?, api_key_enc=?, verify_tls=?, enabled=?, notes=?, updated_at=? WHERE id=?",
                    (name, base_url, web_url, key_enc, 1 if verify else 0, 1 if enabled else 0, notes, db.now_iso(), sid))
        if user_ids is not None:
            con.execute("DELETE FROM user_servers WHERE server_id=?", (sid,))
            for uid in user_ids:
                if con.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
                    con.execute("INSERT OR IGNORE INTO user_servers(user_id, server_id) VALUES(?,?)", (uid, sid))
        db.audit(con, sess["user"]["id"], "server.update", f"#{sid} {name}", self._ip())
        con.commit()
        _web_clear_server(sid)
        row = con.execute("SELECT * FROM mikopbx_servers WHERE id=?", (sid,)).fetchone()
        return self.send_json(200, {"ok": True, "item": _server_public(row, con)})

    # ── операции с базовыми образцами MikoPBX ────────────────────────────────
    def _open_baseline(self, con, bid: int):
        sess = self._auth(con, admin=True, csrf=True)
        row = con.execute("SELECT * FROM baselines WHERE id=?", (bid,)).fetchone()
        if not row:
            raise ApiError(404, "Базовый образец не найден.")
        try:
            graph, info = mikopbx.pull_graph_from_baseline(row["sql_text"])
        except ValueError as exc:
            raise ApiError(422, str(exc))
        stamp = datetime.now().strftime("%d.%m.%Y %H:%M")
        name = f"Из образца: {row['name']} · {stamp}"[:120]
        description = (
            f"Редактируемая схема из образца импорта MikoPBX «{row['name']}» (ID {bid}). "
            "Переносятся IVR-меню, очереди, входящие маршруты и ссылки на внутренние номера; "
            "при применении MIKOcfg назначит новые номера IVR/очередей, участников очередей и звуки нужно проверить в MikoPBX."
        )
        cfg = self._create_config(con, sess["user"], {"name": name, "description": description, "graph": graph}, event="config.imported")
        db.audit(con, sess["user"]["id"], "baseline.open", f"#{bid} {row['name']} -> config #{cfg['id']}", self._ip())
        con.commit()
        return self.send_json(201, {"ok": True, "item": cfg, "info": info, "baseline": _public_baseline(row)})

    # ── загрузка базового образца MikoPBX ────────────────────────────────────
    def _upload_baseline(self, con):
        sess = self._auth(con, admin=True)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "Некорректный размер файла.")
        if length <= 0:
            raise ApiError(400, "Файл пустой.")
        if length > config.MAX_UPLOAD_BYTES:
            raise ApiError(413, f"Файл больше допустимых {config.MAX_UPLOAD_BYTES // (1024 * 1024)} МБ.")
        name = urllib.parse.unquote(self.headers.get("X-Baseline-Name", "")).strip()[:120] or "Образец MikoPBX"
        filename = urllib.parse.unquote(self.headers.get("X-Filename", "")).strip()[:200] or "backup.tar"
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".upload")
        try:
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                tmp.write(chunk); remaining -= len(chunk)
            tmp.close()
            try:
                sql_text = mikopbx.parse_baseline_file(tmp.name, filename)
                meta = mikopbx.analyze_baseline(sql_text)
            except ValueError as exc:
                raise ApiError(422, str(exc))
            now = db.now_iso()
            count = con.execute("SELECT COUNT(*) FROM baselines").fetchone()[0]
            default = 1 if count == 0 else (1 if str(self.headers.get("X-Set-Default", "1")) == "1" else 0)
            if default:
                con.execute("UPDATE baselines SET is_default=0")
            cur = con.execute("INSERT INTO baselines(name, source_filename, sql_text, meta_json, is_default, created_at, created_by) VALUES(?,?,?,?,?,?,?)",
                              (name, filename, sql_text, _json_dump(meta), default, now, sess["user"]["id"]))
            bid = cur.lastrowid
            db.audit(con, sess["user"]["id"], "baseline.upload", f"#{bid} {name}", self._ip())
            con.commit()
            row = con.execute("SELECT * FROM baselines WHERE id=?", (bid,)).fetchone()
            return self.send_json(201, {"ok": True, "item": _public_baseline(row), "sql_bytes": len(sql_text.encode("utf-8"))})
        finally:
            try:
                tmp.close()
            except Exception:
                pass
            try:
                os.unlink(tmp.name)
            except Exception:
                pass

    # ── статика ───────────────────────────────────────────────────────────────
    def _serve_static(self, path: str):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        if rel.startswith("static/"):
            rel = rel[len("static/"):]
        root = config.STATIC_DIR.resolve()
        candidate = (root / rel).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return self._error(404, "Файл не найден.")
        if not candidate.is_file():
            # SPA-маршруты (например /login) отдаём как index.html, если это не файл.
            if "." not in rel:
                candidate = root / "index.html"
            else:
                return self._error(404, "Файл не найден.")
        data = candidate.read_bytes()
        ctype = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
            ctype += "; charset=utf-8"
        self._headers(200, ctype, len(data))
        if self.command != "HEAD":
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass


class MikoServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_close(self):
        _web_close_pool()
        super().server_close()

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


def make_server(host: str = None, port: int = None) -> MikoServer:
    host = host if host is not None else config.HOST
    port = port if port is not None else config.PORT
    return MikoServer((host, port), Handler)


def main() -> None:
    info = db.init_db()
    admin = info.get("admin")
    srv = make_server()
    sys.stderr.write(f"MIKOcfg {__version__} слушает http://{config.HOST}:{config.PORT}\n")
    if admin:
        sys.stderr.write(f"Создан администратор: {admin['username']}.\n")
        if admin.get("generated"):
            sys.stderr.write(f"Начальный пароль сохранён в {config.DATA_DIR / 'admin-initial.txt'}\n")
    threading.Thread(target=_call_report_scheduler_loop, name="mikocfg-report-scheduler", daemon=True).start()
    sys.stderr.write("Планировщик регулярных отчётов о звонках запущен (проверка каждые 30 секунд).\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
