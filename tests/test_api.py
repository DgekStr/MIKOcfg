"""Интеграционные тесты MIKOcfg 1.0.1 (stdlib unittest, без внешних библиотек)."""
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Важно: окружение задаётся до импорта mikocfg (config читает его при импорте).
_TMP = tempfile.mkdtemp(prefix="mikocfg-tests-")
os.environ["MIKOCFG_DATA_DIR"] = _TMP
os.environ["MIKOCFG_ADMIN_PASSWORD"] = "AdminTest12345!"
os.environ["MIKOCFG_ADMIN_EMAIL"] = "admin@example.test"
os.environ["MIKOCFG_ENCRYPTION_KEY"] = "unit-test-encryption-key-0123456789"
os.environ["MIKOCFG_HOST"] = "127.0.0.1"
os.environ["MIKOCFG_PORT"] = "0"

from mikocfg import config, db, mikopbx, notifications, server, security, __version__  # noqa: E402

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
INSERT INTO m_Extensions(number,type,callerid,userid,show_in_phonebook,public_access,is_general_user_number) VALUES('7000','IVR MENU','Старое меню',NULL,'1','1','0');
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
        self.ivrs = [{"id": "IVR-EXIST01", "name": "Старое IVR", "extension": "7001", "actions": [{"digits": "1", "extension": "100"}]}]
        self.queues = [{"id": "QUEUE-EXIST1", "name": "Старая очередь", "extension": "7002", "strategy": "ringall", "timeout_extension": "hangup"}]
        self.routes = [{"id": 10, "rulename": "Старый маршрут", "number": "111", "extension": "7001", "priority": 1, "note": ""}]
        self.extensions = [{"number": "100", "type": "SIP"}, {"number": "7001", "type": "IVR MENU"}]
        self.calls = []

    def list_for(self, kind):
        return getattr(self, kind)

    def create(self, kind, payload):
        arr = self.list_for(kind)
        item = dict(payload)
        if kind == "routes":
            item["id"] = max([int(x.get("id") or 0) for x in arr] + [0]) + 1
        item.setdefault("id", ("IVR-" if kind == "ivrs" else "QUEUE-") + hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:8].upper())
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

    def _kind(self, path):
        prefix = "/pbxcore/api/v3"
        if path.startswith(prefix):
            path = path[len(prefix):]
        for prefix, kind in [("/ivr-menu", "ivrs"), ("/call-queues", "queues"), ("/incoming-routes", "routes")]:
            if path.startswith(prefix):
                return kind
        return None

    def do_GET(self):
        if not self._auth(): return
        path = self.path.split("?", 1)[0]
        if path == "/pbxcore/api/v3/sysinfo":
            return self._send(200, {"success": True, "data": {"version": "3.0.0-mock", "hostname": "mock-mikopbx"}})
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
        data = json.loads(body.decode()); self.assertEqual(data["item"]["name"], "Мини-образец"); self.assertTrue(data["item"]["is_default"]); self.assertEqual(data["item"]["extensions_count"], 3)
        list_data = a.json("GET", "/api/admin/baselines")[1]; self.assertEqual(len(list_data["items"]), 1)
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

    # 7. REST-обмен с мок-MikoPBX: тест, применение, повтор, импорт
    def test_07_rest_exchange(self):
        u = self.user; sid = self.server_id; cid = self.export_cfg_id
        st, res = u.json("POST", f"/api/servers/{sid}/test", {}); self.assertTrue(res["ok"], res); self.assertEqual(res["result"]["version"], "3.0.0-mock")
        st, res = u.json("POST", f"/api/configs/{cid}/apply/{sid}", {}); self.assertTrue(res["ok"], res); s = res["summary"]; self.assertEqual(s["failed"], 0); self.assertEqual(s["created"], 3)
        self.assertEqual(len(MockMikoHandler.state.ivrs), 2); self.assertEqual(len(MockMikoHandler.state.queues), 2); self.assertEqual(len(MockMikoHandler.state.routes), 2)
        # Повторное применение обновляет, а не дублирует
        st, res2 = u.json("POST", f"/api/configs/{cid}/apply/{sid}", {}); s2 = res2["summary"]; self.assertEqual(s2["created"], 0); self.assertEqual(s2["updated"], 3); self.assertEqual(s2["failed"], 0)
        self.assertEqual(len(MockMikoHandler.state.ivrs), 2); self.assertEqual(len(MockMikoHandler.state.queues), 2); self.assertEqual(len(MockMikoHandler.state.routes), 2)
        created_ivr = next(x for x in MockMikoHandler.state.ivrs if x["id"].startswith("IVR-") and x["id"] != "IVR-EXIST01"); self.assertEqual(created_ivr["actions"][0]["extension"], "7601")
        # Импорт из MikoPBX создаёт новую конфигурацию с блоками
        before = len(u.json("GET", "/api/configs")[1]["items"])
        st, pulled = u.json("POST", f"/api/servers/{sid}/pull", {}, expect=201); self.assertGreater(pulled["info"]["nodes"], 3); self.assertGreaterEqual(pulled["info"]["edges"], 2)
        self.assertEqual(len(u.json("GET", "/api/configs")[1]["items"]), before + 1)
        self.assertEqual(len(u.json("GET", "/api/configs")[1]["items"]), before + 1)

    def test_08_admin_protections_and_delete(self):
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
