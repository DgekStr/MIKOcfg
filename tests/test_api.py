"""Интеграционные тесты MIKOcfg 1.0.5 (stdlib unittest, без внешних библиотек)."""
from __future__ import annotations

import hashlib
import http.cookiejar
import io
import json
import os
import sqlite3
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

# Важно: окружение задаётся до импорта mikocfg (config читает его при импорте).
_TMP = tempfile.mkdtemp(prefix="mikocfg-tests-")
os.environ["MIKOCFG_DATA_DIR"] = _TMP
os.environ["MIKOCFG_ADMIN_PASSWORD"] = "AdminTest12345!"
os.environ["MIKOCFG_ADMIN_EMAIL"] = "admin@example.test"
os.environ["MIKOCFG_ENCRYPTION_KEY"] = "unit-test-encryption-key-0123456789"
os.environ["MIKOCFG_HOST"] = "127.0.0.1"
os.environ["MIKOCFG_PORT"] = "0"

from mikocfg import calls, config, db, mikopbx, notifications, server, security, __version__  # noqa: E402

# Тесты не засоряют stderr access-логами встроенного сервера.
server.Handler.log_message = lambda self, fmt, *args: None


def minimal_mikopbx_sql() -> str:
    return """
CREATE TABLE m_Extensions (id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT, type TEXT, callerid TEXT, userid INTEGER, show_in_phonebook TEXT, public_access TEXT, is_general_user_number TEXT);
CREATE TABLE m_IvrMenu (id INTEGER PRIMARY KEY AUTOINCREMENT, uniqid TEXT, extension TEXT, audio_message_id TEXT, name TEXT, timeout INTEGER, timeout_extension TEXT, allow_enter_any_internal_extension TEXT, number_of_repeat INTEGER, description TEXT);
CREATE TABLE m_IvrMenuActions (id INTEGER PRIMARY KEY AUTOINCREMENT, ivr_menu_id TEXT, digits TEXT, extension TEXT);
CREATE TABLE m_CallQueues (id INTEGER PRIMARY KEY AUTOINCREMENT, uniqid TEXT, name TEXT, extension TEXT, strategy TEXT, seconds_to_ring_each_member TEXT, seconds_for_wrapup INTEGER, recive_calls_while_on_a_call TEXT, caller_hear TEXT, announce_position INTEGER, announce_hold_time INTEGER, periodic_announce_sound_id INTEGER, moh_sound_id INTEGER, periodic_announce_frequency INTEGER, timeout_to_redirect_to_extension INTEGER, timeout_extension TEXT, redirect_to_extension_if_empty TEXT, number_unanswered_calls_to_redirect INTEGER, redirect_to_extension_if_unanswered TEXT, number_repeat_unanswered_to_redirect INTEGER, redirect_to_extension_if_repeat_exceeded TEXT, callerid_prefix TEXT, description TEXT);
CREATE TABLE m_CallQueueMembers (id INTEGER PRIMARY KEY AUTOINCREMENT, queue TEXT, extension TEXT, priority INTEGER);
CREATE TABLE m_IncomingRoutingTable (id INTEGER PRIMARY KEY AUTOINCREMENT, rulename TEXT, number TEXT, extension TEXT, provider TEXT, priority INTEGER, timeout INTEGER, action TEXT, note TEXT, audio_message_id TEXT);
CREATE TABLE m_SoundFiles (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, path TEXT, category TEXT);
INSERT INTO m_Extensions(number,type,callerid,userid,show_in_phonebook,public_access,is_general_user_number) VALUES('100','SIP','Оператор',NULL,'1','1','0');
INSERT INTO m_Extensions(number,type,callerid,userid,show_in_phonebook,public_access,is_general_user_number) VALUES('hangup','SYSTEM','hangup',NULL,'1','0','0');
INSERT INTO m_SoundFiles(name,path,category) VALUES('welcome.mp3','/storage/welcome.mp3','custom');
INSERT INTO m_IvrMenu(uniqid,extension,audio_message_id,name,timeout,timeout_extension,allow_enter_any_internal_extension,number_of_repeat,description) VALUES('IVR-OLD00001','7000','','Старое меню',7,'hangup','0',3,'Базовое меню');
INSERT INTO m_IvrMenuActions(ivr_menu_id,digits,extension) VALUES('IVR-OLD00001','1','100');
INSERT INTO m_Extensions(number,type,callerid,userid,show_in_phonebook,public_access,is_general_user_number) VALUES('7000','IVR MENU','Старое меню',NULL,'1','1','0');
""".strip() + "\n"


def roundtrip_mikopbx_sql() -> str:
    """Снимок MikoPBX с существующими IVR, очередью, двумя маршрутами и «Нерабочим временем»."""
    return minimal_mikopbx_sql() + """
CREATE TABLE m_OutWorkTimes (id INTEGER PRIMARY KEY AUTOINCREMENT, date_from TEXT, date_to TEXT,
  weekday_from INTEGER, weekday_to INTEGER, time_from TEXT, time_to TEXT, action TEXT, extension TEXT,
  audio_message_id INTEGER, description TEXT, allowRestriction TEXT, priority INTEGER, calType TEXT,
  calUrl TEXT, calUser TEXT, calSecret TEXT);
INSERT INTO m_OutWorkTimes(id,date_from,date_to,weekday_from,weekday_to,time_from,time_to,action,extension,
  audio_message_id,description,allowRestriction,priority,calType,calUrl,calUser,calSecret)
  VALUES(7,'','',1,5,'00:00','09:00','extension','7000',0,'Будни: 00:00-09:00','0',1,'timeframe','','','');
INSERT INTO m_Extensions(number,type,callerid,userid,show_in_phonebook,public_access,is_general_user_number)
  VALUES('7002','QUEUE','Старая очередь',NULL,'1','1','0');
INSERT INTO m_Extensions(number,type,callerid,userid,show_in_phonebook,public_access,is_general_user_number)
  VALUES('101','SIP','Второй оператор',NULL,'1','1','0');
INSERT INTO m_CallQueues(uniqid,name,extension,strategy,seconds_to_ring_each_member,seconds_for_wrapup,
  recive_calls_while_on_a_call,caller_hear,announce_position,announce_hold_time,timeout_to_redirect_to_extension,
  timeout_extension,redirect_to_extension_if_unanswered,redirect_to_extension_if_empty,description,
  number_unanswered_calls_to_redirect,number_repeat_unanswered_to_redirect,callerid_prefix,
  redirect_to_extension_if_repeat_exceeded,periodic_announce_sound_id,moh_sound_id,periodic_announce_frequency)
  VALUES('QUEUE-OLD0001','Старая очередь','7002','linear','18',5,'1','ringing',1,0,32,'voicemail','','voicemail',
  'Исходная очередь',1,1,'','','','',NULL);
INSERT INTO m_CallQueueMembers(queue,extension,priority) VALUES('QUEUE-OLD0001','100',1);
INSERT INTO m_CallQueueMembers(queue,extension,priority) VALUES('QUEUE-OLD0001','101',2);
INSERT INTO m_IncomingRoutingTable(id,rulename,number,extension,provider,priority,timeout,action,note,audio_message_id)
  VALUES(15,'','','7002','SIP-TEST',1,120,'','catch-all',6);
INSERT INTO m_IncomingRoutingTable(id,rulename,number,extension,provider,priority,timeout,action,note,audio_message_id)
  VALUES(1,'','','100','',9999,300,'extension','',NULL);
""".strip() + "\n"


class ApiClient:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def raw(self, method: str, path: str, data: bytes | None = None, headers: dict | None = None, expect: int | None = None):
        h = dict(headers or {})
        if self.csrf and method not in ("GET", "HEAD"):
            h.setdefault("X-CSRF-Token", self.csrf)
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with self.opener.open(req, timeout=15) as resp:
                body = resp.read()
                if expect is not None and resp.status != expect:
                    raise AssertionError(f"{method} {path}: expected {expect}, got {resp.status}: {body[:300]!r}")
                return resp.status, resp.headers, body
        except urllib.error.HTTPError as exc:
            body = exc.read()
            if expect is not None and exc.code != expect:
                raise AssertionError(f"{method} {path}: expected {expect}, got {exc.code}: {body[:500]!r}")
            return exc.code, exc.headers, body

    def json(self, method: str, path: str, payload=None, expect: int | None = 200, headers: dict | None = None):
        h = {"Accept": "application/json", **(headers or {})}
        raw = None
        if payload is not None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            h["Content-Type"] = "application/json; charset=utf-8"
        status, _h, body = self.raw(method, path, raw, h, expect=expect)
        data = json.loads(body.decode("utf-8")) if body and body[:1] in (b"{", b"[") else body
        if isinstance(data, dict) and data.get("csrfToken"):
            self.csrf = data["csrfToken"]
        return status, data

    def login(self, login: str, password: str):
        st, data = self.json("POST", "/api/auth/login", {"login": login, "password": password})
        return data


# ── Мок MikoPBX REST API v3 ───────────────────────────────────────────────────

class MockMikoState:
    def __init__(self):
        self.ivrs = [{"id": "IVR-EXIST01", "name": "Старое IVR", "extension": "7001", "timeout": 7, "number_of_repeat": 3,
                      "timeout_extension": "hangup", "audio_message_id": "", "allow_enter_any_internal_extension": False,
                      "actions": [{"digits": "1", "extension": "100"}]}]
        self.queues = [{"id": "QUEUE-EXIST1", "name": "Старая очередь", "extension": "7002", "strategy": "ringall",
                        "seconds_to_ring_each_member": "15", "timeout_to_redirect_to_extension": 60,
                        "timeout_extension": "hangup", "redirect_to_extension_if_empty": "hangup",
                        "redirect_to_extension_if_unanswered": "", "members": [{"extension": "100", "priority": 1}],
                        "seconds_for_wrapup": 5, "recive_calls_while_on_a_call": False, "announce_position": True,
                        "announce_hold_time": False, "caller_hear": "ringing", "periodic_announce_frequency": None,
                        "number_unanswered_calls_to_redirect": 1, "number_repeat_unanswered_to_redirect": 1,
                        "callerid_prefix": "", "redirect_to_extension_if_repeat_exceeded": "",
                        "periodic_announce_sound_id": "", "moh_sound_id": ""}]
        self.offwork = [{"id": "7", "description": "Будни: 00:00-09:00", "calType": "timeframe",
                         "date_from": "", "date_to": "", "weekday_from": "1", "weekday_to": "5",
                         "time_from": "00:00", "time_to": "09:00", "priority": 1,
                         "allowRestriction": False, "action": "extension", "extension": "7001",
                         "audio_message_id": ""}]
        self.routes = [{"id": 10, "rulename": "Старый маршрут", "number": "111", "extension": "7001", "priority": 1, "note": ""}]
        self.extensions = [{"number": "100", "type": "SIP"}, {"number": "7001", "type": "IVR MENU"}]
        self.calls = []
        # Синтетический журнал: группа из двух плеч (IVR → голосовая почта)
        # с записями и отдельный отвеченный звонок без записи.
        self.cdr_records = [
            {
                "id": 156, "start": "2026-12-27 18:04:58.482", "endtime": "2026-12-27 18:05:11.469",
                "src_num": "+79066602928", "src_name": "89066602928", "dst_num": "8701", "dst_name": "",
                "did": "admin", "disposition": "NOANSWER", "recordingfile": "/storage/usbdisk1/mikopbx/astspool/monitor/call-156.webm",
                "duration": 13, "billsec": 0, "linkedid": "mikopbx-1",
            },
            {
                "id": 157, "start": "2026-12-27 18:05:11.000", "endtime": "2026-12-27 18:05:20.000",
                "src_num": "+79066602928", "src_name": "89066602928", "dst_num": "voicemail", "dst_name": "",
                "did": "admin", "disposition": "ANSWERED", "recordingfile": "/storage/usbdisk1/mikopbx/astspool/monitor/call-157.webm",
                "duration": 9, "billsec": 9, "linkedid": "mikopbx-1",
            },
            {
                "id": 158, "start": "2026-12-27 18:10:00.000", "endtime": "2026-12-27 18:10:30.000",
                "src_num": "+79990000000", "src_name": "Тестовый абонент", "dst_num": "100", "dst_name": "Оператор",
                "did": "", "disposition": "ANSWERED", "recordingfile": "",
                "duration": 30, "billsec": 25, "linkedid": "mikopbx-2",
            },
        ]

    def list_for(self, kind):
        return getattr(self, kind)

    def create(self, kind, payload):
        arr = self.list_for(kind)
        item = dict(payload)
        if kind == "routes":
            item["id"] = max([int(x.get("id") or 0) for x in arr] + [0]) + 1
        elif kind == "offwork":
            item["id"] = str(max([int(x.get("id") or 0) for x in arr] + [0]) + 1)
        elif kind in ("ivrs", "queues"):
            prefix = "IVR-" if kind == "ivrs" else "QUEUE-"
            item.setdefault("id", prefix + hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:8].upper())
        arr.append(item)
        return item

    def update(self, kind, rid, payload):
        arr = self.list_for(kind)
        for i, item in enumerate(arr):
            if str(item.get("id")) == str(rid):
                new = dict(payload); new["id"] = item["id"]; arr[i] = new; return new
        return None


class MockMikoHandler(BaseHTTPRequestHandler):
    state: MockMikoState = None

    def log_message(self, *args):
        pass

    def _send(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def _auth(self):
        if self.headers.get("Authorization") != "Bearer test-api-key":
            self._send(401, {"success": False, "messages": {"error": ["Invalid token"]}}); return False
        return True

    @staticmethod
    def _token(rid) -> str:
        return hashlib.sha1(f"recording-{rid}".encode()).hexdigest()

    def _with_urls(self, record: dict) -> dict:
        out = dict(record)
        if out.get("recordingfile"):
            token = self._token(out["id"])
            out["playback_url"] = f"/pbxcore/api/v3/cdr:playback?token={token}"
            out["download_url"] = f"/pbxcore/api/v3/cdr:download?token={token}"
        else:
            out["recordingfile"] = ""
            out["playback_url"] = ""
            out["download_url"] = ""
        return out

    def _send_raw(self, status, data: bytes, content_type="audio/webm"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _cdr_groups(self, params: dict):
        def first(name):
            return (params.get(name) or [""])[0]
        records = list(self.state.cdr_records)
        date_from, date_to = first("dateFrom"), first("dateTo")
        if date_from:
            records = [r for r in records if r["start"][:10] >= date_from]
        if date_to:
            records = [r for r in records if r["start"][:10] < date_to]
        for name in ("src_num", "dst_num", "did"):
            value = first(name).lower()
            if value:
                records = [r for r in records if value in str(r.get(name) or "").lower()]
        disposition = first("disposition").upper()
        if disposition:
            records = [r for r in records if str(r.get("disposition") or "").upper() == disposition]
        search = first("search").lower()
        if search:
            records = [r for r in records if search in (str(r.get("src_num") or "") + " " + str(r.get("dst_num") or "") + " " + str(r.get("src_name") or "") + " " + str(r.get("did") or "")).lower()]
        linkedid = first("linkedid")
        if linkedid:
            records = [r for r in records if r.get("linkedid") == linkedid]

        grouped = (first("grouped") or "true").lower() not in ("0", "false", "no", "off")
        sort = first("sort") or "start"
        order = (first("order") or "desc").lower()

        def sort_value(item):
            if sort == "id":
                return int(item.get("id") or 0)
            if sort in ("duration", "billsec"):
                return int(item.get(sort) or 0)
            return str(item.get(sort) or "")

        if grouped:
            by_linked = {}
            for record in records:
                by_linked.setdefault(record["linkedid"], []).append(record)
            items = []
            for linked, legs in by_linked.items():
                legs = sorted(legs, key=lambda r: (r["start"], r["id"]))
                first_leg = legs[0]
                group = {
                    "linkedid": linked, "start": first_leg["start"],
                    "src_num": first_leg["src_num"], "src_name": first_leg.get("src_name", ""),
                    "dst_num": first_leg["dst_num"], "dst_name": first_leg.get("dst_name", ""),
                    "did": first_leg.get("did", ""),
                    "disposition": "ANSWERED" if any(r.get("disposition") == "ANSWERED" for r in legs) else first_leg.get("disposition", ""),
                    "totalDuration": sum(int(r.get("duration") or 0) for r in legs),
                    "totalBillsec": sum(int(r.get("billsec") or 0) for r in legs),
                    "records": [self._with_urls(r) for r in legs],
                }
                for leg in legs:
                    if leg.get("did"):
                        group["dst_num"] = leg["did"]
                        group["dst_name"] = ""
                        group["did"] = leg["did"]
                items.append(group)
            if sort == "id":
                items.sort(key=lambda g: max(int(r["id"]) for r in g["records"]), reverse=(order == "desc"))
            elif sort == "start":
                items.sort(key=lambda g: max(r["start"] for r in g["records"]), reverse=(order == "desc"))
            else:
                items.sort(key=lambda g: str(g.get(sort) or ""), reverse=(order == "desc"))
        else:
            items = [self._with_urls(r) for r in records]
            items.sort(key=sort_value, reverse=(order == "desc"))

        limit = int(first("limit") or 50)
        offset = int(first("offset") or 0)
        page = items[offset:offset + limit]
        return {
            "records": page,
            "pagination": {"total": len(items), "limit": limit, "offset": offset, "hasMore": offset + limit < len(items)},
        }

    def _kind(self, path):
        prefix = "/pbxcore/api/v3"
        if path.startswith(prefix):
            path = path[len(prefix):]
        for prefix, kind in [("/ivr-menu", "ivrs"), ("/call-queues", "queues"), ("/incoming-routes", "routes"),
                             ("/off-work-times", "offwork")]:
            if path.startswith(prefix):
                return kind
        return None

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path, params = parsed.path, urllib.parse.parse_qs(parsed.query)
        # Публичный токен записи, как в MikoPBX: Bearer здесь не требуется.
        if path in ("/pbxcore/api/v3/cdr:playback", "/pbxcore/api/v3/cdr:download"):
            token = (params.get("token") or [""])[0]
            for record in self.state.cdr_records:
                if record.get("recordingfile") and token == self._token(record["id"]):
                    return self._send_raw(200, f"mock-recording-{record['id']}".encode())
            return self._send(404, {"result": False, "messages": {"error": ["Invalid or expired playback token"]}})
        if not self._auth(): return
        if path == "/pbxcore/api/v3/sysinfo:getInfo":
            text = "──────── PBXVersion ────────\n\n3.0.0-mock\n\n──────── Environment ────────\n"
            return self._send(200, {"result": True, "data": {"content": text}})
        if path == "/pbxcore/api/v3/sysinfo":
            # Реальный MikoPBX 2026.11.1 не поддерживает getList у sysinfo.
            return self._send(422, {"result": False, "messages": {"error": ["Unknown action - getList in MikoPBX\\PBXCoreREST\\Lib\\SysinfoManagementProcessor"]}})
        if path == "/pbxcore/api/v3/cdr":
            return self._send(200, {"result": True, "data": self._cdr_groups(params)})
        if path == "/pbxcore/api/v3/cdr:getMetadata":
            starts = [r["start"] for r in self.state.cdr_records]
            return self._send(200, {"result": True, "data": {"earliestDate": min(starts) if starts else "", "latestDate": max(starts) if starts else "", "hasRecords": bool(starts)}})
        if path.startswith("/pbxcore/api/v3/cdr/"):
            record_id = path.rsplit("/", 1)[-1]
            record = next((r for r in self.state.cdr_records if str(r["id"]) == record_id), None)
            if not record:
                return self._send(404, {"result": False, "messages": {"error": ["CDR record not found"]}})
            return self._send(200, {"result": True, "data": self._with_urls(record)})
        if path == "/pbxcore/api/v3/off-work-times":
            return self._send(200, {"result": True, "data": self.state.offwork})
        if path.startswith("/pbxcore/api/v3/off-work-times/"):
            rid = path.rsplit("/", 1)[-1]
            item = next((r for r in self.state.offwork if str(r.get("id")) == rid), None)
            if not item:
                return self._send(404, {"result": False, "messages": {"error": ["off-work-time not found"]}})
            return self._send(200, {"result": True, "data": item})
        if path.startswith("/pbxcore/api/v3/ivr-menu/"):
            rid = path.rsplit("/", 1)[-1]
            item = next((r for r in self.state.ivrs if str(r.get("id")) == rid), None)
            if not item:
                return self._send(404, {"result": False, "messages": {"error": ["ivr not found"]}})
            return self._send(200, {"result": True, "data": item})
        if path.startswith("/pbxcore/api/v3/call-queues/"):
            rid = path.rsplit("/", 1)[-1]
            item = next((r for r in self.state.queues if str(r.get("id")) == rid), None)
            if not item:
                return self._send(404, {"result": False, "messages": {"error": ["queue not found"]}})
            return self._send(200, {"result": True, "data": item})
        if path.startswith("/pbxcore/api/v3/incoming-routes/"):
            rid = path.rsplit("/", 1)[-1]
            item = next((r for r in self.state.routes if str(r.get("id")) == rid), None)
            if not item:
                return self._send(404, {"result": False, "messages": {"error": ["route not found"]}})
            return self._send(200, {"result": True, "data": item})
        if path == "/pbxcore/api/v3/extensions":
            return self._send(200, {"success": True, "data": self.state.extensions})
        kind = self._kind(path)
        if kind:
            return self._send(200, {"success": True, "data": self.state.list_for(kind)})
        self._send(404, {"success": False, "messages": "not found"})

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    def do_POST(self):
        if not self._auth(): return
        path = self.path.split("?", 1)[0]; kind = self._kind(path)
        if not kind: return self._send(404, {"success": False})
        payload = self._body(); item = self.state.create(kind, payload); self.state.calls.append(("POST", kind, item))
        self._send(201, {"success": True, "data": item})

    def do_PUT(self):
        if not self._auth(): return
        path = self.path.split("?", 1)[0]; kind = self._kind(path)
        if not kind: return self._send(404, {"success": False})
        rid = path.rsplit("/", 1)[-1]; payload = self._body(); item = self.state.update(kind, rid, payload)
        if not item: return self._send(404, {"success": False, "messages": "not found"})
        self.state.calls.append(("PUT", kind, item)); self._send(200, {"success": True, "data": item})

    def do_PATCH(self):
        if not self._auth(): return
        path = self.path.split("?", 1)[0]; kind = self._kind(path)
        if not kind: return self._send(404, {"success": False})
        rid = path.rsplit("/", 1)[-1]; payload = self._body(); arr = self.state.list_for(kind)
        current = next((item for item in arr if str(item.get("id")) == str(rid)), None)
        if not current: return self._send(404, {"success": False, "messages": "not found"})
        merged = {**current, **payload, "id": current["id"]}
        item = self.state.update(kind, rid, merged)
        self.state.calls.append(("PATCH", kind, item)); self._send(200, {"success": True, "data": item})


class MockMikoWebHandler(BaseHTTPRequestHandler):
    """Мини-веб-интерфейс MikoPBX с абсолютными путями и cookie-сессией."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, status, body, content_type="text/html; charset=utf-8", extra=None):
        raw = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        for key, value in (extra or []):
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        cookie = self.headers.get("Cookie") or ""
        if path == "/":
            return self._send(200, """<!doctype html><html><head>
<link rel="stylesheet" href="/admin-cabinet/assets/app.css">
<script src="/admin-cabinet/assets/app.js"></script></head>
<body><form action="/admin-cabinet/login" method="post"><input name="login"></form>
<script>window.globalRootUrl='/admin-cabinet/';</script></body></html>""")
        if path == "/admin-cabinet/assets/app.css":
            return self._send(200, "body{background:url(/admin-cabinet/assets/bg.png)}", "text/css")
        if path == "/admin-cabinet/assets/app.js":
            return self._send(200, "fetch('/pbxcore/api/v3/auth:login'); var x='/api/v3/extensions';", "application/javascript")
        if path == "/admin-cabinet/extensions/index":
            if "refreshToken=ok" not in cookie:
                self.send_response(302)
                self.send_header("Location", "/admin-cabinet/session/index")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._send(200, "<!doctype html><html><body><h1>MikoPBX Admin</h1></body></html>")
        if path == "/admin-cabinet/session/index":
            return self._send(200, "<!doctype html><html><body><h1>MikoPBX Login</h1></body></html>")
        if path == "/pbxcore/api/v3/echo":
            ok = self.headers.get("Authorization") == "Bearer jwt" and "refreshToken=ok" in cookie
            return self._send(200, json.dumps({"result": ok, "data": {"authorized": ok}}),
                              "application/json", None if ok else None)
        return self._send(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if path == "/pbxcore/api/v3/auth:login":
            form = urllib.parse.parse_qs(raw.decode("utf-8", "replace"))
            login = (form.get("login") or [""])[0]
            password = (form.get("password") or [""])[0]
            if login == "admin" and password == "secret":
                return self._send(
                    200,
                    json.dumps({"result": True, "data": {"accessToken": "jwt", "expiresIn": 900,
                                                         "homePage": "/admin-cabinet/extensions/index"}}),
                    "application/json",
                    [("Set-Cookie", "refreshToken=ok; Path=/pbxcore/api/v3; HttpOnly")],
                )
            return self._send(401, json.dumps({"result": False, "messages": {"error": ["Invalid login"]}}),
                              "application/json")
        if path == "/pbxcore/api/v3/auth:logout":
            return self._send(200, json.dumps({"result": True}), "application/json",
                              [("Set-Cookie", "refreshToken=; Path=/pbxcore/api/v3; Max-Age=0; HttpOnly")])
        return self._send(404, "not found", "text/plain; charset=utf-8")


class WebhookCapture(BaseHTTPRequestHandler):
    requests = []
    def log_message(self, *args): pass
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); raw = self.rfile.read(n)
        WebhookCapture.requests.append({"path": self.path, "headers": dict(self.headers), "body": raw.decode("utf-8", "replace")})
        out = b"ok"; self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)


class MikoCfgTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.init_info = db.init_db()
        cls.httpd = server.make_server("127.0.0.1", 0)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True); cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"
        MockMikoHandler.state = MockMikoState()
        cls.mock = ThreadingHTTPServer(("127.0.0.1", 0), MockMikoHandler)
        cls.mock_port = cls.mock.server_address[1]
        threading.Thread(target=cls.mock.serve_forever, daemon=True).start()
        cls.webhook = ThreadingHTTPServer(("127.0.0.1", 0), WebhookCapture)
        cls.webhook_port = cls.webhook.server_address[1]
        threading.Thread(target=cls.webhook.serve_forever, daemon=True).start()
        cls.admin = ApiClient(cls.base)
        cls.admin.login("admin", "AdminTest12345!")
        cls.user = None
        cls.user_id = None
        cls.server_id = None
        cls.user2 = None
        cls.cfg_id = None

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown(); cls.httpd.server_close()
        cls.mock.shutdown(); cls.mock.server_close(); cls.webhook.shutdown(); cls.webhook.server_close()

    # 1. Базовая авторизация и CSRF
    def test_01_health_auth_csrf(self):
        c = ApiClient(self.base)
        st, data = c.json("GET", "/api/health"); self.assertEqual(data["version"], __version__); self.assertEqual(data["name"], "MIKOcfg")
        # Favicon: корректный ICO с сигнатурой, отдаётся сервисом и подключён в <head>.
        st, fav_headers, fav_body = c.raw("GET", "/favicon.ico", expect=200)
        self.assertEqual(fav_body[:4], b"\x00\x00\x01\x00")
        self.assertTrue(fav_headers.get("Content-Type", "").startswith("image/"))
        st, _, html_body = c.raw("GET", "/", expect=200)
        self.assertIn(b'rel="icon"', html_body)
        self.assertIn(b'href="/favicon.ico"', html_body)
        c.json("GET", "/api/auth/me", expect=401)
        c.json("POST", "/api/auth/login", {"login": "admin", "password": "wrong-password"}, expect=401)
        c.json("POST", "/api/auth/login", {"login": "admin", "password": "AdminTest12345!"}, expect=200)
        # Без CSRF изменение отклоняется
        saved_csrf = c.csrf; c.csrf = ""
        c.raw("PUT", "/api/auth/profile", json.dumps({"full_name": "x", "email": "x@example.test"}).encode(), {"Content-Type": "application/json"}, expect=403)
        c.csrf = saved_csrf
        # Пароль хранится только как scrypt-хеш
        con = db.connect(); h = con.execute("SELECT password_hash FROM users WHERE username='admin'").fetchone()["password_hash"]; con.close()
        self.assertTrue(h.startswith("scrypt$")); self.assertNotIn("AdminTest12345!", h)

    # 2. Сервер MikoPBX, шифрование ключа, назначение пользователей
    def test_02_admin_server_and_user(self):
        a = self.admin
        st, data = a.json("POST", "/api/admin/servers", {
            "name": "Mock MikoPBX", "base_url": f"http://127.0.0.1:{self.mock_port}", "web_url": f"http://127.0.0.1:{self.mock_port}",
            "api_key": "test-api-key", "verify_tls": False, "enabled": True, "notes": "Тестовый стенд", "user_ids": [],
        }, expect=201)
        self.__class__.server_id = data["item"]["id"]
        self.assertNotIn("api_key", data["item"]); self.assertTrue(data["item"]["has_api_key"])
        con = db.connect(); enc = con.execute("SELECT api_key_enc FROM mikopbx_servers WHERE id=?", (self.server_id,)).fetchone()["api_key_enc"]; con.close()
        self.assertTrue(enc.startswith("enc:v1:")); self.assertNotIn("test-api-key", enc)
        # Неверный адрес отклоняется
        a.json("POST", "/api/admin/servers", {"name": "Bad", "base_url": "ftp://bad", "api_key": "x"}, expect=422)
        # Создаём пользователя с лимитом 2 и доступом к серверу
        st, data = a.json("POST", "/api/admin/users", {
            "username": "operator", "email": "operator@example.test", "full_name": "Оператор Тестов",
            "role": "user", "password": "OperatorPass123", "max_configs": 2, "server_ids": [self.server_id],
        }, expect=201)
        self.__class__.user_id = data["item"]["id"]; self.assertNotIn("password_hash", data["item"])
        # Логин занят / слабый пароль / дубль email
        a.json("POST", "/api/admin/users", {"username": "operator", "email": "other@example.test", "role": "user", "password": "OperatorPass123"}, expect=409)
        a.json("POST", "/api/admin/users", {"username": "weak", "email": "weak@example.test", "role": "user", "password": "short"}, expect=422)
        self.__class__.user = ApiClient(self.base); self.user.login("operator", "OperatorPass123")
        me = self.user.json("GET", "/api/auth/me")[1]; self.assertEqual(me["user"]["role"], "user"); self.assertNotIn("password_hash", me["user"])

    # 3. Роли и разграничение доступа
    def test_03_roles_and_isolation(self):
        u = self.user
        u.json("GET", "/api/admin/users", expect=403)
        u.json("PUT", "/api/admin/settings", {"config_copy_limit": 99}, expect=403)
        u.json("POST", "/api/admin/servers", {"name": "hack", "base_url": "http://x", "api_key": "x"}, expect=403)
        servers = u.json("GET", "/api/servers")[1]["items"]; self.assertEqual([s["id"] for s in servers], [self.server_id]); self.assertNotIn("api_key", servers[0])
        # Второй сервер не назначен пользователю
        st, data = self.admin.json("POST", "/api/admin/servers", {"name": "OnlyAdmin", "base_url": f"http://127.0.0.1:{self.mock_port}", "api_key": "test-api-key", "verify_tls": False, "user_ids": []}, expect=201)
        u.json("POST", f"/api/servers/{data['item']['id']}/test", {}, expect=403)
        self.admin.json("DELETE", f"/api/admin/servers/{data['item']['id']}", expect=200)
        # Профиль и пароль
        st, p = u.json("PUT", "/api/auth/profile", {"full_name": "Оператор Обновлённый", "email": "operator2@example.test"}); self.assertEqual(p["user"]["full_name"], "Оператор Обновлённый")
        u.json("POST", "/api/auth/change-password", {"current_password": "wrong", "new_password": "NewOperatorPass123"}, expect=403)
        u.json("POST", "/api/auth/change-password", {"current_password": "OperatorPass123", "new_password": "short"}, expect=422)
        # Вторая сессия должна инвалидироваться после смены пароля
        second = ApiClient(self.base); second.login("operator", "OperatorPass123")
        st, cp = u.json("POST", "/api/auth/change-password", {"current_password": "OperatorPass123", "new_password": "NewOperatorPass123"}); self.assertTrue(cp["ok"])
        second.json("GET", "/api/auth/me", expect=401)
        u.login("operator2@example.test", "NewOperatorPass123")
        # Возвращаем удобный пароль для следующих тестов через админа
        self.admin.json("PUT", f"/api/admin/users/{self.user_id}", {"password": "OperatorPass123"}, expect=200)
        u.login("operator", "OperatorPass123")

    # 4. Конфигурации, квоты и ревизии
    def test_04_configs_quotas_revisions(self):
        u = self.user
        graph = {"version": 1, "nodes": [{"id": "n1", "type": "start", "x": 20, "y": 20, "props": {}}, {"id": "n2", "type": "ivr", "x": 300, "y": 20, "props": {"items": [{"key": "1", "label": "Продажи"}]}}], "edges": [{"id": "e1", "from": "n1", "fromPort": "out", "to": "n2", "toPort": "in"}]}
        st, data = u.json("POST", "/api/configs", {"name": "Схема оператора", "description": "Первая", "graph": graph}, expect=201)
        self.__class__.cfg_id = data["item"]["id"]; self.assertEqual(data["item"]["blocks"], 2)
        # Плохая схема отклоняется
        u.json("POST", "/api/configs", {"name": "Bad", "graph": {"version": 1, "nodes": [{"id": "x", "type": "dragon"}], "edges": []}}, expect=422)
        # Лимит пользователя = 2 (персональный override)
        list_data = u.json("GET", "/api/configs")[1]; self.assertEqual(list_data["used"], 1); self.assertEqual(list_data["limit"], 2)
        u.json("POST", f"/api/configs/{self.cfg_id}/copy", {}, expect=201)
        # Третья копия запрещена
        u.json("POST", "/api/configs", {"name": "Третья", "graph": graph}, expect=409)
        u.json("POST", f"/api/configs/{self.cfg_id}/copy", {}, expect=409)
        items = u.json("GET", "/api/configs")[1]["items"]; self.assertEqual(len(items), 2); self.assertTrue(any("копия" in i["name"] for i in items))
        # Обновление = новая ревизия и запись предыдущей
        graph2 = json.loads(json.dumps(graph)); graph2["nodes"].append({"id": "n3", "type": "hangup", "x": 600, "y": 20, "props": {}})
        st, upd = u.json("PUT", f"/api/configs/{self.cfg_id}", {"name": "Схема оператора", "description": "Обновлено", "graph": graph2}); self.assertEqual(upd["item"]["revision"], 2); self.assertEqual(upd["item"]["blocks"], 3)
        con = db.connect(); vers = con.execute("SELECT COUNT(*) FROM config_versions WHERE config_id=?", (self.cfg_id,)).fetchone()[0]; con.close(); self.assertEqual(vers, 1)
        # Администратор не читает чужую конфигурацию (владелец = пользователь)
        self.admin.json("GET", f"/api/configs/{self.cfg_id}", expect=404)
        # Чужой пользователь тоже
        self.admin.json("POST", "/api/admin/users", {"username": "viewer", "email": "viewer@example.test", "full_name": "Наблюдатель", "role": "user", "password": "ViewerPass12345"}, expect=201)
        self.__class__.user2 = ApiClient(self.base); self.user2.login("viewer", "ViewerPass12345")
        self.user2.json("GET", f"/api/configs/{self.cfg_id}", expect=404)

    # 5. Настройки, лимиты и уведомления (Mattermost + webhook)
    def test_05_settings_notifications(self):
        a = self.admin
        st, initial = a.json("GET", "/api/admin/settings")
        self.assertFalse(initial["call_reports"]["enabled"]); self.assertFalse(initial["call_reports"]["smtp_ready"])
        a.json("PUT", "/api/admin/settings", {"call_reports": {"enabled": True}}, expect=422)
        hook = f"http://127.0.0.1:{self.webhook_port}/custom"
        mm = f"http://127.0.0.1:{self.webhook_port}/hooks/mm"
        st, data = a.json("PUT", "/api/admin/settings", {"config_copy_limit": 5, "mikopbx_extension_start": 7600, "notifications": {
            "email": {"enabled": False},
            "mattermost": {"enabled": True, "webhook_url": mm, "channel": "alerts", "username": "MIKOcfg"},
            "webhook": {"enabled": True, "url": hook, "secret": "hook-secret"},
        }})
        n = data["notifications"]; self.assertEqual(data["config_copy_limit"], 5); self.assertTrue(n["mattermost"]["webhook_set"]); self.assertTrue(n["webhook"]["url_set"]); self.assertNotIn("hook-secret", json.dumps(data)); self.assertNotIn(mm, json.dumps(data))
        # Пустые секреты не затирают сохранённые
        a.json("PUT", "/api/admin/settings", {"notifications": {"mattermost": {"enabled": True, "webhook_url": ""}, "webhook": {"enabled": True, "url": "", "secret": ""}}})
        WebhookCapture.requests.clear()
        st, res = a.json("POST", "/api/admin/notifications/test", {"channel": "mattermost"}); self.assertTrue(res["ok"], res)
        st, res = a.json("POST", "/api/admin/notifications/test", {"channel": "webhook"}); self.assertTrue(res["ok"], res)
        self.assertGreaterEqual(len(WebhookCapture.requests), 2)
        paths = [r["path"] for r in WebhookCapture.requests]; self.assertIn("/custom", paths); self.assertIn("/hooks/mm", paths)
        custom = [r for r in WebhookCapture.requests if r["path"] == "/custom"][0]
        self.assertEqual(custom["headers"].get("X-Mikocfg-Secret"), "hook-secret")
        body = json.loads(custom["body"]); self.assertEqual(body["event"], "test"); self.assertEqual(body["source"], "MIKOcfg")
        mmreq = [r for r in WebhookCapture.requests if r["path"] == "/hooks/mm"][0]; self.assertIn("MIKOcfg", json.loads(mmreq["body"])["text"])
        # Включение email без SMTP-сервера отклоняется
        a.json("PUT", "/api/admin/settings", {"notifications": {"email": {"enabled": True, "host": "", "from": "", "to": ""}}}, expect=422)
        # Событие сохранения конфигурации уходит в каналы (асинхронно)
        before = len(WebhookCapture.requests)
        self.user.json("PUT", f"/api/configs/{self.cfg_id}", {"name": "Схема оператора", "description": "Уведомление", "graph": {"version": 1, "nodes": [], "edges": []}})
        deadline = time.time() + 5
        while time.time() < deadline and len(WebhookCapture.requests) < before + 2: time.sleep(0.1)
        self.assertGreaterEqual(len(WebhookCapture.requests), before + 2)
        # Возвращаем лимит 3, чтобы дальнейшие тесты ожидали его
        a.json("PUT", "/api/admin/settings", {"config_copy_limit": 3})
        self.assertEqual(a.json("GET", "/api/admin/settings")[1]["config_copy_limit"], 3)

    # 6. Базовый образец и генерация TAR для MikoPBX
    def test_06_baseline_and_export(self):
        a = self.admin
        # Для экспортных тестов расширяем персональный лимит пользователя.
        a.json("PUT", f"/api/admin/users/{self.user_id}", {"max_configs": 10})
        sql = minimal_mikopbx_sql()
        raw = sql.encode("utf-8")
        st, _, body = a.raw("POST", "/api/admin/baselines", raw, {"Content-Type": "application/octet-stream", "X-Filename": "mini.sql", "X-Baseline-Name": urllib.parse.quote("Мини-образец"), "X-Set-Default": "1"}, expect=201)
        data = json.loads(body.decode()); bid = data["item"]["id"]; self.assertEqual(data["item"]["name"], "Мини-образец"); self.assertTrue(data["item"]["is_default"]); self.assertEqual(data["item"]["extensions_count"], 3)
        list_data = a.json("GET", "/api/admin/baselines")[1]; self.assertEqual(len(list_data["items"]), 1)
        # Образец открывается в конструкторе как редактируемая схема и создаёт конфигурацию.
        self.user.json("POST", f"/api/admin/baselines/{bid}/open", {}, expect=403)
        st, opened = a.json("POST", f"/api/admin/baselines/{bid}/open", {}, expect=201)
        self.assertIn("Из образца", opened["item"]["name"])
        info = opened["info"]; self.assertGreaterEqual(info["ivr_menus"], 1); self.assertGreaterEqual(info["nodes"], 3); self.assertGreaterEqual(info["edges"], 2)
        nodes = opened["item"]["graph"]["nodes"]; types = [n["type"] for n in nodes]
        self.assertIn("start", types); self.assertIn("ivr", types); self.assertIn("extension", types)
        ivr_node = next(n for n in nodes if n["type"] == "ivr")
        self.assertEqual(ivr_node["props"]["items"][0]["key"], "1"); self.assertEqual(ivr_node["props"]["items"][0]["label"], "100")
        ext_node = next(n for n in nodes if n["type"] == "extension"); self.assertEqual(ext_node["props"]["number"], "100")
        self.assertTrue(any(e["from"] == ivr_node["id"] and e["fromPort"] == "1" and e["to"] == ext_node["id"] for e in opened["item"]["graph"]["edges"]))
        a.json("POST", "/api/admin/baselines/999/open", {}, expect=404)
        self.assertEqual(len(a.json("GET", "/api/admin/baselines")[1]["items"]), 1)
        # Схема с IVR, очередью, DID-условием и неподдерживаемым playback
        graph = {"version": 1, "nodes": [
            {"id": "n1", "type": "start", "x": 20, "y": 200, "props": {}},
            {"id": "n2", "type": "condition", "x": 260, "y": 160, "props": {"condition": "DID = 4951234567"}},
            {"id": "n3", "type": "ivr", "x": 560, "y": 20, "props": {"items": [{"key": "1", "label": "Продажи"}, {"key": "2", "label": "Оператор"}, {"key": "0", "label": "Голос"}]}},
            {"id": "n4", "type": "queue", "x": 900, "y": 20, "props": {"name": "Продажи", "timeout": 45, "strategy": "roundrobin"}},
            {"id": "n5", "type": "extension", "x": 900, "y": 240, "props": {"number": "100", "fullName": "Оператор"}},
            {"id": "n6", "type": "hangup", "x": 1200, "y": 40, "props": {}},
            {"id": "n7", "type": "hangup", "x": 1200, "y": 260, "props": {}},
            {"id": "n8", "type": "playback", "x": 560, "y": 420, "props": {"source": "welcome.mp3"}},
            {"id": "n9", "type": "hangup", "x": 900, "y": 470, "props": {}},
        ], "edges": [
            {"id": "e1", "from": "n1", "fromPort": "out", "to": "n2", "toPort": "in"},
            {"id": "e2", "from": "n2", "fromPort": "yes", "to": "n3", "toPort": "in"},
            {"id": "e3", "from": "n2", "fromPort": "no", "to": "n6", "toPort": "in"},
            {"id": "e4", "from": "n3", "fromPort": "1", "to": "n4", "toPort": "in"},
            {"id": "e5", "from": "n3", "fromPort": "2", "to": "n5", "toPort": "in"},
            {"id": "e6", "from": "n3", "fromPort": "0", "to": "n8", "toPort": "in"},
            {"id": "e7", "from": "n4", "fromPort": "out", "to": "n7", "toPort": "in"},
            {"id": "e8", "from": "n8", "fromPort": "out", "to": "n9", "toPort": "in"},
        ]}
        st, cfg = self.user.json("POST", "/api/configs", {"name": "Экспорт-тест", "graph": graph}, expect=201)
        cid = cfg["item"]["id"]
        # Пользователь не может выбирать произвольный baseline_id
        self.user.json("GET", f"/api/configs/{cid}/export-mikopbx?baseline_id=999", expect=403)
        st, headers, body = self.user.raw("GET", f"/api/configs/{cid}/export-mikopbx", expect=200)
        self.assertIn("application/x-tar", headers.get("Content-Type", "")); self.assertIn("mikopbx-import-", headers.get("Content-Disposition", ""))
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:") as tf:
            names = tf.getnames()
            self.assertIn("/cf/conf/mikopbx.db", names); self.assertTrue(any(n.endswith("/flist.txt") for n in names)); self.assertTrue(any(n.endswith("/config.json") for n in names))
            dump = tf.extractfile("/cf/conf/mikopbx.db").read().decode("utf-8")
            flist = tf.extractfile([n for n in names if n.endswith("/flist.txt")][0]).read().decode("utf-8")
            self.assertIn("backup-config:/cf/conf/mikopbx.db", flist)
        con = sqlite3.connect(":memory:"); con.executescript(dump)
        self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        ivr = con.execute("SELECT uniqid, extension, name, description FROM m_IvrMenu WHERE description LIKE ?", (f"MIKOcfg #{cid}:%",)).fetchall(); self.assertEqual(len(ivr), 1)
        acts = con.execute("SELECT digits, extension FROM m_IvrMenuActions WHERE ivr_menu_id=?", (ivr[0][0],)).fetchall(); self.assertEqual(dict(acts), {"1": "7601", "2": "100"})
        q = con.execute("SELECT extension, strategy, timeout_to_redirect_to_extension FROM m_CallQueues WHERE description LIKE ?", (f"MIKOcfg #{cid}:%",)).fetchone(); self.assertEqual(tuple(q), ("7601", "rrmemory", 45))
        route = con.execute("SELECT number, extension, provider FROM m_IncomingRoutingTable WHERE note LIKE ?", (f"MIKOcfg #{cid}:%",)).fetchone(); self.assertEqual(tuple(route), ("4951234567", "7600", "none"))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM m_IvrMenu WHERE uniqid='IVR-OLD00001'").fetchone()[0], 1)  # базовые данные сохранены
        con.close()
        # Повторный экспорт идемпотентен
        st, _, body2 = self.user.raw("GET", f"/api/configs/{cid}/export-mikopbx", expect=200)
        with tarfile.open(fileobj=io.BytesIO(body2), mode="r:") as tf:
            dump2 = tf.extractfile("/cf/conf/mikopbx.db").read().decode("utf-8")
        con = sqlite3.connect(":memory:"); con.executescript(dump2)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM m_IvrMenu WHERE description LIKE ?", (f"MIKOcfg #{cid}:%",)).fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM m_CallQueues WHERE description LIKE ?", (f"MIKOcfg #{cid}:%",)).fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM m_Extensions WHERE number IN ('7600','7601')").fetchone()[0], 2)
        con.close()
        # План содержит предупреждения по playback и очереди без участников
        plan = self.user.json("GET", f"/api/configs/{cid}/exchange-plan")[1]["plan"]
        self.assertTrue(any("Голосовое сообщение" in w for w in plan["warnings"])); self.assertTrue(any("без участников" in w for w in plan["warnings"]))
        self.__class__.export_cfg_id = cid
        self.__class__.export_graph = graph

    # 7. REST-обмен с мок-MikoPBX: тест, применение только админом, повтор, импорт
    def test_07_rest_exchange(self):
        u = self.user; a = self.admin; sid = self.server_id; cid = self.export_cfg_id
        st, res = u.json("POST", f"/api/servers/{sid}/test", {}); self.assertTrue(res["ok"], res); self.assertEqual(res["result"]["version"], "3.0.0-mock")
        self.assertIn("/sysinfo:getInfo", res["result"]["endpoint"])
        # Клиент не может применять схемы к живой MikoPBX.
        u.json("POST", f"/api/configs/{cid}/apply/{sid}", {}, expect=403)
        st, admin_cfg = a.json("POST", "/api/configs", {"name": "Админ-экспорт", "description": "Применение только администратором", "graph": self.export_graph}, expect=201)
        admin_cid = admin_cfg["item"]["id"]
        st, res = a.json("POST", f"/api/configs/{admin_cid}/apply/{sid}", {}); self.assertTrue(res["ok"], res); s = res["summary"]; self.assertEqual(s["failed"], 0); self.assertEqual(s["created"], 3)
        self.assertEqual(len(MockMikoHandler.state.ivrs), 2); self.assertEqual(len(MockMikoHandler.state.queues), 2); self.assertEqual(len(MockMikoHandler.state.routes), 2)
        # Повторное применение обновляет, а не дублирует
        st, res2 = a.json("POST", f"/api/configs/{admin_cid}/apply/{sid}", {}); s2 = res2["summary"]; self.assertEqual(s2["created"], 0); self.assertEqual(s2["updated"], 3); self.assertEqual(s2["failed"], 0)
        self.assertEqual(len(MockMikoHandler.state.ivrs), 2); self.assertEqual(len(MockMikoHandler.state.queues), 2); self.assertEqual(len(MockMikoHandler.state.routes), 2)
        created_ivr = next(x for x in MockMikoHandler.state.ivrs if x["id"].startswith("IVR-") and x["id"] != "IVR-EXIST01"); self.assertEqual(created_ivr["actions"][0]["extension"], "7601")
        # Импорт из MikoPBX создаёт новую конфигурацию с блоками
        before = len(u.json("GET", "/api/configs")[1]["items"])
        st, pulled = u.json("POST", f"/api/servers/{sid}/pull", {}, expect=201); self.assertGreater(pulled["info"]["nodes"], 3); self.assertGreaterEqual(pulled["info"]["edges"], 2)
        self.assertEqual(len(u.json("GET", "/api/configs")[1]["items"]), before + 1)
        self.assertEqual(len(u.json("GET", "/api/configs")[1]["items"]), before + 1)

    # 8. Журнал звонков: фильтры, сводка, права и прослушивание записей
    def test_08_calls_statistics_and_recordings(self):
        u = self.user; sid = self.server_id
        base = f"/api/calls?server_id={sid}&dateFrom=2026-12-27&dateTo=2026-12-27"
        # Пока администратор не включил отчёты, пользователь получает понятный 403.
        u.json("POST", "/api/calls/report", {"server_id": sid, "period": "custom", "dateFrom": "2026-12-27", "dateTo": "2026-12-27"}, expect=403)
        a = self.admin
        st, settings = a.json("PUT", "/api/admin/settings", {
            "notifications": {"email": {"enabled": False, "host": "smtp.example.test", "port": 587, "security": "starttls", "username": "", "password": "", "from": "mikocfg@example.test", "to": ""}},
            "call_reports": {"enabled": True},
        })
        self.assertTrue(settings["call_reports"]["enabled"]); self.assertTrue(settings["call_reports"]["smtp_ready"])
        st, data = u.json("GET", base + "&summary=1")
        self.assertEqual(data["pagination"]["total"], 2)
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["server"]["name"], "Mock MikoPBX")
        self.assertTrue(data["report"]["available"]); self.assertEqual(data["report"]["recipient"], "operator2@example.test")
        first = data["items"][0]
        self.assertIn("recording_count", first)
        self.assertIn("has_recording", first)
        group = next(g for g in data["items"] if g["linkedid"] == "mikopbx-1")
        self.assertEqual(group["recording_count"], 2); self.assertTrue(group["has_recording"])
        self.assertEqual(len(group["records"]), 2); self.assertTrue(group["records"][0]["has_recording"])
        # Внутренние пути и временные токены не должны попадать в браузер.
        dumped = json.dumps(data, ensure_ascii=False)
        self.assertNotIn("playback_url", dumped); self.assertNotIn("download_url", dumped)
        self.assertNotIn("recordingfile", dumped); self.assertNotIn("/storage/", dumped)
        summary = data["summary"]
        self.assertEqual(summary["total"], 2); self.assertEqual(summary["scanned"], 2); self.assertFalse(summary["coverage"]["truncated"])
        self.assertEqual(summary["answered"], 2); self.assertEqual(summary["unanswered"], 0)
        self.assertEqual(summary["total_duration"], 52); self.assertEqual(summary["total_billsec"], 34)
        self.assertEqual(summary["unique_sources"], 2); self.assertEqual(summary["by_disposition"]["ANSWERED"], 2)

        # Фильтры по полям и страницы.
        st, src = u.json("GET", base + "&src_num=79066602928"); self.assertEqual(src["pagination"]["total"], 1)
        self.assertEqual(src["items"][0]["linkedid"], "mikopbx-1")
        st, did = u.json("GET", base + "&did=admin"); self.assertEqual(did["pagination"]["total"], 1)
        st, search = u.json("GET", base + "&search=" + urllib.parse.quote("Тестовый")); self.assertEqual(search["pagination"]["total"], 1)
        self.assertEqual(search["items"][0]["linkedid"], "mikopbx-2")
        st, noans = u.json("GET", base + "&disposition=NOANSWER"); self.assertEqual(noans["pagination"]["total"], 1)
        self.assertEqual(calls.parse_filters({"disposition": ["CANCEL"]})["disposition"], "CANCEL")
        st, page1 = u.json("GET", base + "&limit=1&summary=1")
        self.assertEqual(len(page1["items"]), 1); self.assertEqual(page1["pagination"]["total"], 2); self.assertTrue(page1["pagination"]["hasMore"])
        # Сводка считается по всем группам, даже если на странице одна.
        self.assertEqual(page1["summary"]["scanned"], 2)
        st, flat = u.json("GET", base + "&grouped=false"); self.assertEqual(flat["pagination"]["total"], 3)
        self.assertTrue(all("has_recording" in x for x in flat["items"]))
        u.json("GET", f"/api/calls?server_id={sid}&dateFrom=2026-12-27", expect=422)
        u.json("GET", f"/api/calls?server_id={sid}&dateFrom=2026-12-28&dateTo=2026-12-27", expect=422)
        u.json("GET", f"/api/calls?server_id={sid}&dateFrom=2024-01-01&dateTo=2026-12-27", expect=422)
        u.json("GET", "/api/calls", expect=422)
        self.user2.json("GET", base, expect=403)

        # Запись отдаётся только через авторизованный прокси, с inline/attachment и Range.
        rec = f"/api/calls/recording?server_id={sid}&id=156"
        st, headers, body = u.raw("GET", rec, expect=200)
        self.assertEqual(body, b"mock-recording-156"); self.assertIn("audio/", headers.get("Content-Type", ""))
        self.assertEqual(headers.get("Accept-Ranges"), "bytes"); self.assertIn("inline", headers.get("Content-Disposition", ""))
        st, headers, body = u.raw("GET", rec, headers={"Range": "bytes=0-3"}, expect=206)
        self.assertEqual(body, b"mock"); self.assertEqual(headers.get("Content-Range"), "bytes 0-3/18")
        st, headers, body = u.raw("GET", rec, headers={"Range": "bytes=4-"}, expect=206)
        self.assertEqual(body, b"-recording-156"); self.assertEqual(headers.get("Content-Range"), "bytes 4-17/18")
        st, headers, body = u.raw("GET", rec, headers={"Range": "bytes=999-"}, expect=416)
        self.assertEqual(body, b""); self.assertEqual(headers.get("Content-Range"), "bytes */18")
        st, headers, body = u.raw("GET", rec + "&download=1", expect=200)
        self.assertEqual(body, b"mock-recording-156"); self.assertIn("attachment", headers.get("Content-Disposition", ""))
        st, headers, body = u.raw("HEAD", rec, expect=200); self.assertEqual(body, b"")
        u.json("GET", f"/api/calls/recording?server_id={sid}&id=158", expect=404)
        u.json("GET", f"/api/calls/recording?server_id={sid}&id=999", expect=404)
        u.json("GET", f"/api/calls/recording?server_id={sid}&id=abc", expect=422)
        self.user2.json("GET", rec, expect=403)

        # Периоды отчёта и email-отправка (SMTP подменяем, письмо не уходит наружу).
        self.assertEqual(calls.apply_report_period({"period": "day"}, date(2026, 12, 27))["dateFrom"], "2026-12-27")
        week = calls.apply_report_period({"period": "week"}, date(2026, 12, 27))
        self.assertEqual((week["dateFrom"], week["dateTo"]), ("2026-12-21", "2026-12-27"))
        month = calls.apply_report_period({"period": "month"}, date(2026, 12, 27))
        self.assertEqual((month["dateFrom"], month["dateTo"]), ("2026-11-28", "2026-12-27"))
        year = calls.apply_report_period({"period": "year"}, date(2026, 12, 27))
        self.assertEqual((year["dateFrom"], year["dateTo"]), ("2025-12-28", "2026-12-27"))
        with self.assertRaises(ValueError):
            calls.apply_report_period({"period": "custom"}, date(2026, 12, 27))

        captured = {}
        def fake_send_email(cfg, subject, text, **kwargs):
            captured.update({"cfg": cfg, "subject": subject, "text": text, **kwargs})
            return True, "Письмо отправлено получателям: 1"
        with mock.patch.object(notifications, "send_email", side_effect=fake_send_email):
            st, report = u.json("POST", "/api/calls/report", {
                "server_id": sid, "period": "custom", "dateFrom": "2026-12-27", "dateTo": "2026-12-27",
            })
        self.assertTrue(report["ok"]); self.assertEqual(report["recipient"], "operator2@example.test")
        self.assertEqual(report["dateFrom"], "2026-12-27"); self.assertEqual(report["total"], 2)
        self.assertEqual(captured["recipients"], "operator2@example.test")
        self.assertEqual(captured["cfg"]["host"], "smtp.example.test")
        self.assertIn("Mock MikoPBX", captured["subject"]); self.assertIn("27.12.2026", captured["subject"])
        self.assertIn("MIKOcfg · Отчёт о звонках", captured["text"])
        self.assertIn("+79066602928", captured["html"]); self.assertIn("+79990000000", captured["html"])
        self.assertEqual(len(captured["attachments"]), 1)
        csv_name, csv_type, csv_data = captured["attachments"][0]
        self.assertEqual((csv_name, csv_type), ("calls_2026-12-27_2026-12-27.csv", "text/csv"))
        self.assertTrue(csv_data.startswith(b"\xef\xbb\xbf")); self.assertIn("+79066602928", csv_data.decode("utf-8-sig"))
        self.assertIn("Линия входа", csv_data.decode("utf-8-sig"))
        # Ошибка SMTP возвращает 502 и пишется в журнал.
        with mock.patch.object(notifications, "send_email", return_value=(False, "SMTP down")):
            u.json("POST", "/api/calls/report", {
                "server_id": sid, "period": "custom", "dateFrom": "2026-12-27", "dateTo": "2026-12-27",
            }, expect=502)
        con = db.connect()
        logs = [dict(r) for r in con.execute("SELECT channel,event,status,detail FROM notification_log WHERE event='calls.report' ORDER BY id")]
        audits = [r[0] for r in con.execute("SELECT action FROM audit_log WHERE action='calls.report'")]
        con.close()
        self.assertEqual(logs[0]["status"], "ok"); self.assertEqual(logs[-1]["status"], "error"); self.assertIn("SMTP down", logs[-1]["detail"])
        self.assertEqual(len(audits), 2)

    def test_09_admin_protections_and_delete(self):
        a = self.admin
        # Нельзя удалить/отключить себя или последнего администратора
        a.json("DELETE", "/api/admin/users/1", expect=409)
        a.json("PUT", "/api/admin/users/1", {"role": "user"}, expect=409)
        a.json("PUT", "/api/admin/users/1", {"is_active": False}, expect=409)
        # Настройка пользователя: снять доступ к серверу, затем вернуть
        uid = self.user_id; sid = self.server_id
        a.json("PUT", f"/api/admin/users/{uid}", {"server_ids": []})
        self.assertEqual(self.user.json("GET", "/api/servers")[1]["items"], [])
        a.json("PUT", f"/api/admin/users/{uid}", {"server_ids": [sid]})
        self.assertEqual(len(self.user.json("GET", "/api/servers")[1]["items"]), 1)
        # Удаление другого пользователя
        users = a.json("GET", "/api/admin/users")[1]["items"]; viewer = next(u for u in users if u["username"] == "viewer")
        a.json("DELETE", f"/api/admin/users/{viewer['id']}", expect=200)
        # Выход завершает сессию
        c = ApiClient(self.base); c.login("operator", "OperatorPass123"); c.json("POST", "/api/auth/logout", {}); c.json("GET", "/api/auth/me", expect=401)

    def test_10_pull_and_plan_preserve_details(self):
        previous_state = MockMikoHandler.state
        self.addCleanup(setattr, MockMikoHandler, "state", previous_state)
        MockMikoHandler.state = MockMikoState()
        client = mikopbx.MikoPBXClient(f"http://127.0.0.1:{self.mock_port}", "test-api-key", verify_tls=False)

        graph, info = mikopbx.pull_graph_from_mikopbx(client)
        self.assertEqual((info["ivr_menus"], info["call_queues"], info["incoming_routes"], info["outwork_times"]),
                         (1, 1, 1, 1))
        self.assertEqual(info["outwork_groups"], 1)
        start = next(n for n in graph["nodes"] if n["type"] == "start")
        self.assertEqual([(r["id"], r["number"], r["extension"]) for r in start["props"]["sourceRoutes"]],
                         [("10", "111", "7001")])
        queue = next(n for n in graph["nodes"] if n["type"] == "queue")
        self.assertEqual(queue["props"]["sourceId"], "QUEUE-EXIST1")
        self.assertEqual(queue["props"]["failover"],
                         {"timeout": "hangup", "empty": "hangup", "unanswered": "", "primary": "hangup"})
        self.assertEqual(queue["props"]["sourceSettings"]["seconds_for_wrapup"], 5)
        ivr = next(n for n in graph["nodes"] if n["type"] == "ivr")
        self.assertEqual((ivr["props"]["sourceId"], ivr["props"]["sourceName"], ivr["props"]["timeout"]),
                         ("IVR-EXIST01", "Старое IVR", 7))
        condition = next(n for n in graph["nodes"] if n["type"] == "condition")
        self.assertEqual(condition["props"]["conditionKind"], "outwork")
        self.assertEqual([r["id"] for r in condition["props"]["outworkRules"]], ["7"])

        plan = mikopbx.build_plan(graph, config_id=91, config_name="Roundtrip")
        self.assertEqual(plan["warnings"], [])
        self.assertEqual(plan["entry_extension"], "7001")
        self.assertEqual(plan["stats"], {"ivr_menus": 1, "call_queues": 1, "incoming_routes": 1,
                                         "outwork_times": 1, "warnings": 0})
        ivr_plan = plan["resources"]["ivr_menus"][0]
        self.assertEqual((ivr_plan["id"], ivr_plan["extension"], ivr_plan["name"]),
                         ("IVR-EXIST01", "7001", "Старое IVR"))
        self.assertTrue(ivr_plan["imported"])
        queue_plan = plan["resources"]["call_queues"][0]
        self.assertEqual((queue_plan["id"], queue_plan["extension"], queue_plan["strategy"]),
                         ("QUEUE-EXIST1", "7002", "ringall"))
        self.assertEqual((queue_plan["timeout_to_redirect_to_extension"], queue_plan["timeout_extension"],
                          queue_plan["redirect_to_extension_if_unanswered"], queue_plan["redirect_to_extension_if_empty"]),
                         (60, "hangup", "", "hangup"))
        self.assertEqual(queue_plan["seconds_for_wrapup"], 5)
        route_plan = plan["resources"]["incoming_routes"][0]
        self.assertEqual((route_plan["id"], route_plan["number"], route_plan["extension"]),
                         ("10", "111", "7001"))
        self.assertTrue(route_plan["imported"])
        outwork_plan = plan["resources"]["outwork_times"][0]
        self.assertEqual((outwork_plan["id"], outwork_plan["extension"], outwork_plan["calType"]),
                         ("7", "7001", "timeframe"))

        result = mikopbx.push_plan(client, plan)
        self.assertEqual((result["created"], result["updated"], result["failed"]), (0, 4, 0))
        self.assertEqual((len(MockMikoHandler.state.ivrs), len(MockMikoHandler.state.queues),
                          len(MockMikoHandler.state.routes), len(MockMikoHandler.state.offwork)), (1, 1, 1, 1))
        queue_state = MockMikoHandler.state.queues[0]
        self.assertEqual((queue_state["id"], queue_state["redirect_to_extension_if_unanswered"],
                          queue_state["redirect_to_extension_if_empty"]), ("QUEUE-EXIST1", "", "hangup"))
        self.assertEqual((queue_state["seconds_for_wrapup"], queue_state["caller_hear"]), (5, "ringing"))
        self.assertEqual(MockMikoHandler.state.ivrs[0]["id"], "IVR-EXIST01")
        self.assertEqual(MockMikoHandler.state.routes[0]["id"], 10)
        self.assertEqual(MockMikoHandler.state.offwork[0]["id"], "7")
        repeat = mikopbx.push_plan(client, plan)
        self.assertEqual((repeat["created"], repeat["updated"], repeat["failed"]), (0, 4, 0))
        self.assertEqual(len(MockMikoHandler.state.offwork), 1)

    def test_11_tar_roundtrip_preserves_imported_entities(self):
        sql = roundtrip_mikopbx_sql()
        graph, info = mikopbx.pull_graph_from_baseline(sql)
        self.assertEqual((info["ivr_menus"], info["call_queues"], info["incoming_routes"], info["outwork_times"]),
                         (1, 1, 2, 1))
        queue = next(n for n in graph["nodes"] if n["type"] == "queue")
        self.assertEqual(queue["props"]["members"], ["100", "101"])
        self.assertEqual(queue["props"]["strategy"], "linear")
        self.assertEqual(queue["props"]["failover"],
                         {"timeout": "voicemail", "empty": "voicemail", "unanswered": "", "primary": "voicemail"})
        plan = mikopbx.build_plan(graph, config_id=92, config_name="TAR roundtrip")
        self.assertEqual(plan["stats"]["incoming_routes"], 2)
        self.assertEqual(plan["warnings"], [])

        def tar_dump():
            data, _name, stats = mikopbx.generate_mikopbx_backup(sql, plan, 92, "TAR roundtrip")
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tf:
                return tf.extractfile("/cf/conf/mikopbx.db").read().decode("utf-8"), stats

        dump, stats = tar_dump()
        self.assertEqual((stats["ivr_menus"], stats["call_queues"], stats["incoming_routes"], stats["outwork_times"]),
                         (1, 1, 2, 1))
        con = sqlite3.connect(":memory:")
        try:
            con.executescript(dump)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM m_IvrMenu").fetchone()[0], 1)
            ivr_row = con.execute(
                "SELECT extension, timeout, timeout_extension, audio_message_id, allow_enter_any_internal_extension, "
                "number_of_repeat, description FROM m_IvrMenu WHERE uniqid = 'IVR-OLD00001'"
            ).fetchone()
            self.assertEqual(tuple(ivr_row), ("7000", 7, "hangup", "", "0", 3, "Базовое меню"))
            self.assertEqual(con.execute("SELECT digits, extension FROM m_IvrMenuActions WHERE ivr_menu_id = 'IVR-OLD00001'").fetchall(),
                             [("1", "100")])
            self.assertEqual(con.execute("SELECT COUNT(*) FROM m_CallQueues").fetchone()[0], 1)
            queue_row = con.execute(
                "SELECT extension, strategy, seconds_to_ring_each_member, seconds_for_wrapup, "
                "recive_calls_while_on_a_call, caller_hear, announce_position, announce_hold_time, "
                "timeout_to_redirect_to_extension, timeout_extension, redirect_to_extension_if_unanswered, "
                "redirect_to_extension_if_empty, description, number_unanswered_calls_to_redirect "
                "FROM m_CallQueues WHERE uniqid = 'QUEUE-OLD0001'"
            ).fetchone()
            self.assertEqual(tuple(queue_row), ("7002", "linear", "18", 5, "1", "ringing", 1, 0, 32, "voicemail",
                                                "", "voicemail", "Исходная очередь", 1))
            members = con.execute("SELECT extension, priority FROM m_CallQueueMembers WHERE queue = 'QUEUE-OLD0001' ORDER BY priority").fetchall()
            self.assertEqual([tuple(x) for x in members], [("100", 1), ("101", 2)])
            routes = [tuple(r) for r in con.execute(
                "SELECT id, number, extension, provider, priority, timeout, action, note, audio_message_id "
                "FROM m_IncomingRoutingTable ORDER BY id"
            ).fetchall()]
            self.assertEqual(routes, [(1, "", "100", "", 9999, 300, "extension", "", None),
                                      (15, "", "7002", "SIP-TEST", 1, 120, "", "catch-all", "6")])
            outwork = con.execute(
                "SELECT id, weekday_from, weekday_to, time_from, time_to, priority, action, extension, "
                "description, calType, calUrl FROM m_OutWorkTimes"
            ).fetchall()
            self.assertEqual([tuple(x) for x in outwork],
                             [(7, 1, 5, "00:00", "09:00", 1, "extension", "7000", "Будни: 00:00-09:00", "timeframe", "")])
        finally:
            con.close()

        dump2, _stats2 = tar_dump()
        con = sqlite3.connect(":memory:")
        try:
            con.executescript(dump2)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM m_IvrMenu").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM m_CallQueues").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM m_IncomingRoutingTable").fetchone()[0], 2)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM m_OutWorkTimes").fetchone()[0], 1)
        finally:
            con.close()

    def test_12_default_config_selection(self):
        a = self.admin
        a.json("POST", "/api/admin/users", {
            "username": "defaultuser", "email": "defaultuser@example.test", "full_name": "Пользователь по умолчанию",
            "role": "user", "password": "DefaultUserPass123", "max_configs": 5,
        }, expect=201)
        u = ApiClient(self.base)
        u.login("defaultuser", "DefaultUserPass123")
        self.assertEqual(u.json("GET", "/api/configs")[1]["items"], [])
        graph = {"version": 1, "nodes": [
            {"id": "n1", "type": "start", "x": 20, "y": 20, "props": {}},
            {"id": "n2", "type": "ivr", "x": 300, "y": 20, "props": {"items": [{"key": "1", "label": "Продажи"}]}},
        ], "edges": [{"id": "e1", "from": "n1", "fromPort": "out", "to": "n2", "toPort": "in"}]}

        st, first = u.json("POST", "/api/configs", {"name": "Основная", "graph": graph}, expect=201)
        self.assertTrue(first["item"]["is_default"])
        first_id = first["item"]["id"]
        st, second = u.json("POST", "/api/configs", {"name": "Резервная", "graph": graph}, expect=201)
        self.assertFalse(second["item"]["is_default"])
        second_id = second["item"]["id"]
        self.assertEqual([i["id"] for i in u.json("GET", "/api/configs")[1]["items"] if i["is_default"]], [first_id])

        # Копия не перехватывает отметку по умолчанию у исходной конфигурации.
        st, copied = u.json("POST", f"/api/configs/{first_id}/copy", {}, expect=201)
        self.assertFalse(copied["item"]["is_default"])
        copied_id = copied["item"]["id"]
        self.assertEqual([i["id"] for i in u.json("GET", "/api/configs")[1]["items"] if i["is_default"]], [first_id])

        st, chosen = u.json("PUT", f"/api/configs/{second_id}/default", {"is_default": True})
        self.assertTrue(chosen["item"]["is_default"])
        self.assertEqual([i["id"] for i in u.json("GET", "/api/configs")[1]["items"] if i["is_default"]], [second_id])
        st, cleared = u.json("PUT", f"/api/configs/{second_id}/default", {"is_default": False})
        self.assertFalse(cleared["item"]["is_default"])
        self.assertEqual([i["id"] for i in u.json("GET", "/api/configs")[1]["items"] if i["is_default"]], [])

        # Чужую конфигурацию отметить нельзя.
        self.user.json("PUT", f"/api/configs/{first_id}/default", {"is_default": True}, expect=404)

        # При удалении конфигурации по умолчанию отметка переходит к последней изменённой.
        u.json("PUT", f"/api/configs/{first_id}/default", {"is_default": True})
        u.json("DELETE", f"/api/configs/{first_id}", expect=200)
        items = u.json("GET", "/api/configs")[1]["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual([i["id"] for i in items if i["is_default"]], [copied_id])

        st, third = u.json("POST", "/api/configs", {"name": "Третья", "graph": graph, "is_default": True}, expect=201)
        self.assertTrue(third["item"]["is_default"])
        items = u.json("GET", "/api/configs")[1]["items"]
        self.assertEqual([i["id"] for i in items if i["is_default"]], [third["item"]["id"]])
        self.assertEqual(items[0]["id"], third["item"]["id"])

    def test_13_web_proxy_rewrites_paths_and_keeps_cookie(self):
        web = ThreadingHTTPServer(("127.0.0.1", 0), MockMikoWebHandler)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        web_port = web.server_address[1]
        sid = None
        try:
            st, created = self.admin.json("POST", "/api/admin/servers", {
                "name": "Web mock MikoPBX", "base_url": f"http://127.0.0.1:{web_port}",
                "web_url": f"http://127.0.0.1:{web_port}", "api_key": "web-test",
                "verify_tls": False, "enabled": True, "user_ids": [],
            }, expect=201)
            sid = created["item"]["id"]
            base = f"/mikopbx-web/{sid}/"

            st, headers, body = self.admin.raw("GET", base, expect=200)
            text = body.decode("utf-8")
            self.assertIn(f'href="{base}admin-cabinet/assets/app.css"', text)
            self.assertIn(f'src="{base}admin-cabinet/assets/app.js"', text)
            self.assertIn(f"globalRootUrl='{base}admin-cabinet/'", text)
            self.assertNotIn('href="/admin-cabinet/', text)
            self.assertIn("__mikocfgVisibilityPauseInstalled", text)
            st, _, body = self.admin.raw("GET", base + "admin-cabinet/assets/app.js", expect=200)
            js = body.decode("utf-8")
            self.assertIn(f"fetch('{base}pbxcore/api/v3/auth:login')", js)
            self.assertIn(f"'{base}api/v3/extensions'", js)
            st, _, body = self.admin.raw("GET", base + "admin-cabinet/assets/app.css", expect=200)
            self.assertIn(f"url({base}admin-cabinet/assets/bg.png)", body.decode("utf-8"))

            self.user.raw("GET", base, expect=403)
            form_headers = {"Content-Type": "application/x-www-form-urlencoded"}
            login_body = urllib.parse.urlencode({"login": "admin", "password": "secret"}).encode()
            self.admin.raw("POST", base + "pbxcore/api/v3/auth:login", login_body,
                           {**form_headers, "Origin": "https://evil.example"}, expect=403)

            bad_body = urllib.parse.urlencode({"login": "admin", "password": "wrong"}).encode()
            st, _, body = self.admin.raw("POST", base + "pbxcore/api/v3/auth:login", bad_body, form_headers, expect=401)
            self.assertFalse(json.loads(body.decode("utf-8"))["result"])

            st, headers, body = self.admin.raw("POST", base + "pbxcore/api/v3/auth:login", login_body,
                                               form_headers, expect=200)
            self.assertNotIn("Set-Cookie", headers)
            login_data = json.loads(body.decode("utf-8"))
            self.assertTrue(login_data["result"])
            self.assertEqual(login_data["data"]["homePage"], base + "admin-cabinet/extensions/index")

            st, _, body = self.admin.raw("GET", base + "admin-cabinet/extensions/index", expect=200)
            self.assertIn("MikoPBX Admin", body.decode("utf-8"))
            st, _, body = self.admin.raw("GET", base + "pbxcore/api/v3/echo",
                                         headers={"Authorization": "Bearer jwt"}, expect=200)
            self.assertTrue(json.loads(body.decode("utf-8"))["result"])

            self.admin.raw("POST", base + "pbxcore/api/v3/auth:logout", b"", form_headers, expect=200)
            st, _, body = self.admin.raw("GET", base + "admin-cabinet/extensions/index", expect=200)
            self.assertIn("MikoPBX Login", body.decode("utf-8"))
        finally:
            if sid:
                try:
                    self.admin.json("DELETE", f"/api/admin/servers/{sid}", expect=200)
                except Exception:
                    pass
            web.shutdown()
            web.server_close()

    def test_14_scheduled_report_settings_and_due_run(self):
        self.admin.json("PUT", "/api/admin/settings", {
            "notifications": {"email": {
                "enabled": False, "host": "smtp.example.test", "port": 587, "security": "starttls",
                "username": "", "password": "", "from": "mikocfg@example.test", "to": "",
            }},
            "call_reports": {"enabled": True},
        })
        st, settings = self.user.json("GET", "/api/calls/schedule")
        self.assertTrue(settings["report"]["enabled"])
        self.assertTrue(settings["report"]["smtp_ready"])
        self.assertTrue(settings["report"]["available"])
        self.assertIn(self.server_id, [s["id"] for s in settings["servers"]])
        self.assertEqual(settings["recipient"], "operator2@example.test")
        self.assertFalse(settings["schedule"]["enabled"])

        base_payload = {"enabled": True, "server_id": self.server_id, "frequency": "daily",
                        "send_time": "08:00", "weekday": 1, "day_of_month": 1}
        self.user.json("PUT", "/api/calls/schedule", {**base_payload, "frequency": "hourly"}, expect=422)
        self.user.json("PUT", "/api/calls/schedule", {**base_payload, "send_time": "25:99"}, expect=422)
        self.user.json("PUT", "/api/calls/schedule", {**base_payload, "server_id": 999999}, expect=404)
        st, saved = self.user.json("PUT", "/api/calls/schedule", base_payload)
        self.assertTrue(saved["schedule"]["enabled"])
        self.assertEqual(saved["schedule"]["server_id"], self.server_id)
        self.assertEqual(saved["schedule"]["send_time"], "08:00")

        con = db.connect()
        con.execute("UPDATE call_report_schedules SET last_run_date='' WHERE user_id=?", (self.user_id,))
        con.commit()
        con.close()

        sent = []
        def fake_send(cfg, subject, text, **kwargs):
            sent.append({"subject": subject, "text": text, **kwargs})
            return True, "Отправлено"

        fixed_now = datetime(2026, 12, 28, 12, 0, 0)
        with mock.patch.object(notifications, "send_email", side_effect=fake_send):
            results = server.run_due_call_reports(now=fixed_now)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["user_id"], self.user_id)
        self.assertEqual(results[0]["status"], "ok", results)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["recipients"], "operator2@example.test")
        self.assertIn("MIKOcfg · Отчёт о звонках", sent[0]["subject"])
        self.assertIn("27.12.2026", sent[0]["subject"])
        self.assertEqual(results[0]["report"]["total"], 2)

        con = db.connect()
        row = con.execute("SELECT * FROM call_report_schedules WHERE user_id=?", (self.user_id,)).fetchone()
        con.close()
        self.assertEqual(row["last_status"], "ok")
        self.assertEqual(row["last_run_date"], "2026-12-28")
        self.assertTrue(row["last_sent_at"])
        self.assertTrue(row["last_attempt_at"])

        with mock.patch.object(notifications, "send_email", side_effect=fake_send):
            repeat = server.run_due_call_reports(now=fixed_now)
        self.assertEqual(repeat, [])
        self.assertEqual(len(sent), 1)

        self.assertTrue(server._report_schedule_due(
            {"enabled": 1, "frequency": "weekly", "weekday": 1, "send_time": "08:00", "last_run_date": ""},
            datetime(2026, 12, 28, 8, 0),
        ))
        self.assertFalse(server._report_schedule_due(
            {"enabled": 1, "frequency": "weekly", "weekday": 2, "send_time": "08:00", "last_run_date": ""},
            datetime(2026, 12, 28, 8, 0),
        ))
        self.assertTrue(server._report_schedule_due(
            {"enabled": 1, "frequency": "monthly", "day_of_month": 28, "send_time": "08:00", "last_run_date": ""},
            datetime(2026, 12, 28, 8, 0),
        ))
        self.assertFalse(server._report_schedule_due(
            {"enabled": 1, "frequency": "monthly", "day_of_month": 27, "send_time": "08:00", "last_run_date": ""},
            datetime(2026, 12, 28, 8, 0),
        ))

        st, disabled = self.user.json("PUT", "/api/calls/schedule", {**base_payload, "enabled": False})
        self.assertFalse(disabled["schedule"]["enabled"])

    def test_15_calls_require_assigned_server_for_admin_too(self):
        st, listing = self.admin.json("GET", "/api/servers")
        mock_server = next(s for s in listing["items"] if s["id"] == self.server_id)
        self.assertFalse(mock_server["assigned"])
        st, user_listing = self.user.json("GET", "/api/servers")
        self.assertTrue(next(s for s in user_listing["items"] if s["id"] == self.server_id)["assigned"])

        self.admin.json("GET", f"/api/calls?server_id={self.server_id}&dateFrom=2026-12-27&dateTo=2026-12-27", expect=403)
        self.admin.json("GET", f"/api/calls/recording?server_id={self.server_id}&id=156", expect=403)
        self.admin.json("POST", "/api/calls/report", {"server_id": self.server_id, "period": "day"}, expect=403)
        st, schedule = self.admin.json("GET", "/api/calls/schedule")
        self.assertNotIn(self.server_id, [s["id"] for s in schedule["servers"]])

        st, user_calls = self.user.json("GET", f"/api/calls?server_id={self.server_id}&dateFrom=2026-12-27&dateTo=2026-12-27&summary=1")
        self.assertEqual(len(user_calls["items"]), 2)

        st, me = self.admin.json("GET", "/api/auth/me")
        admin_id = me["user"]["id"]
        st, admin_servers = self.admin.json("GET", "/api/admin/servers")
        server = next(s for s in admin_servers["items"] if s["id"] == self.server_id)
        user_ids = sorted(set(server.get("user_ids") or []) | {admin_id})
        st, updated = self.admin.json("PUT", f"/api/admin/servers/{self.server_id}", {"user_ids": user_ids})
        self.assertIn(admin_id, updated["item"]["user_ids"])

        st, listing = self.admin.json("GET", "/api/servers")
        self.assertTrue(next(s for s in listing["items"] if s["id"] == self.server_id)["assigned"])
        st, admin_calls = self.admin.json("GET", f"/api/calls?server_id={self.server_id}&dateFrom=2026-12-27&dateTo=2026-12-27&summary=1")
        self.assertEqual(len(admin_calls["items"]), 2)
        st, schedule = self.admin.json("GET", "/api/calls/schedule")
        self.assertIn(self.server_id, [s["id"] for s in schedule["servers"]])


class EmailCompositionTests(unittest.TestCase):
    def test_send_email_html_and_attachment(self):
        sent = {}

        class FakeSMTP:
            def __init__(self, host, port, timeout=None):
                sent["connect"] = (host, port)
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False
            def ehlo(self):
                pass
            def starttls(self, context=None):
                pass
            def login(self, *args):
                pass
            def send_message(self, msg, from_addr=None, to_addrs=None):
                sent.update({"msg": msg, "from": from_addr, "to": to_addrs})

        cfg = {"enabled": False, "host": "smtp.example.test", "port": 25, "security": "none", "username": "", "password": "", "from": "mikocfg@example.test", "to": ""}
        with mock.patch.object(notifications.smtplib, "SMTP", FakeSMTP):
            ok, detail = notifications.send_email(
                cfg, "Тема отчёта", "plain body", recipients="user@example.test", html="<b>html body</b>",
                attachments=[("calls.csv", "text/csv", b"\xef\xbb\xbfa;b\r\n")],
            )
        self.assertTrue(ok, detail)
        msg = sent["msg"]
        self.assertEqual(msg["Subject"], "Тема отчёта"); self.assertEqual(msg["To"], "user@example.test")
        self.assertEqual(sent["to"], ["user@example.test"]); self.assertEqual(sent["from"], "mikocfg@example.test")
        self.assertTrue(msg.is_multipart())
        self.assertIn("plain body", msg.get_body(preferencelist=("plain",)).get_content())
        self.assertIn("<b>html body</b>", msg.get_body(preferencelist=("html",)).get_content())
        attachments = list(msg.iter_attachments())
        self.assertEqual(len(attachments), 1); self.assertEqual(attachments[0].get_filename(), "calls.csv")
        self.assertEqual(attachments[0].get_content_type(), "text/csv")
        self.assertTrue(attachments[0].get_payload(decode=True).startswith(b"\xef\xbb\xbf"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
