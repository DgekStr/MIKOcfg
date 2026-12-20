"""Обмен с MikoPBX: REST API v3, план маршрутизации и импортируемый backup-TAR.

Формат файла импорта взят из образца MikoPBX: это tar-архив резервной копии,
в котором лежит SQL-дамп `/cf/conf/mikopbx.db`, а также `flist.txt`, `config.json`
и `progress.txt` в `/storage/usbdisk1/mikopbx/backup/backup_<id>/`.
MIKOcfg загружает такой образец как базовый дамп, аккуратно добавляет в него
сущности из визуальной схемы (IVR-меню, очереди, входящие маршруты) и отдаёт
готовый tar для «Загрузить резервную копию» в MikoPBX.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import sqlite3
import ssl
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import deque
from datetime import datetime, timezone

from . import USER_AGENT, __version__

class MikoPBXError(Exception):
    def __init__(self, message: str, status: int | None = None, payload=None):
        super().__init__(message)
        self.status = status
        self.payload = payload


def normalize_base_url(value: str) -> tuple[str, str]:
    """Возвращает (корень веб-интерфейса, базу API v3)."""
    url = (value or "").strip()
    if not url:
        raise ValueError("Укажите адрес MikoPBX.")
    if "://" not in url:
        url = "https://" + url
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise ValueError("Адрес MikoPBX должен начинаться с http:// или https://.")
    path = p.path.rstrip("/")
    if path.endswith("/pbxcore/api/v3"):
        root_path = path[: -len("/pbxcore/api/v3")]
    elif "/pbxcore/api/v3/" in path:
        root_path = path.split("/pbxcore/api/v3/", 1)[0]
    else:
        root_path = path
    root = urllib.parse.urlunparse((p.scheme, p.netloc, root_path or "", "", "", "")).rstrip("/")
    return root, root + "/pbxcore/api/v3"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ── REST-клиент MikoPBX v3 ────────────────────────────────────────────────────

class MikoPBXClient:
    def __init__(self, base_url: str, api_key: str, verify_tls: bool = True, timeout: int = 12):
        self.root, self.api_base = normalize_base_url(base_url)
        self.api_key = api_key or ""
        self.timeout = timeout
        self.ssl_context = ssl.create_default_context()
        if not verify_tls:
            self.ssl_context.check_hostname = False
            self.ssl_context.verify_mode = ssl.CERT_NONE

    def _request(self, method: str, path: str, payload=None, params: dict | None = None, timeout: int | None = None):
        url = self.api_base + "/" + path.lstrip("/")
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json", "User-Agent": USER_AGENT}
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, method=method.upper(), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout, context=self.ssl_context) as resp:
                raw = resp.read()
                status = resp.status
        except urllib.error.HTTPError as exc:
            raw = exc.read(8000)
            try:
                err_payload = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                err_payload = None
            message = f"HTTP {exc.code}"
            if isinstance(err_payload, dict):
                msgs = err_payload.get("messages") or err_payload.get("message") or err_payload.get("error")
                if isinstance(msgs, dict):
                    msgs = msgs.get("error") or msgs.get("messages") or msgs
                if msgs:
                    message = f"HTTP {exc.code}: {str(msgs)[:500]}"
            raise MikoPBXError(message, exc.code, err_payload)
        except urllib.error.URLError as exc:
            raise MikoPBXError(f"Нет связи с MikoPBX: {exc.reason}")
        except Exception as exc:
            raise MikoPBXError(f"Ошибка запроса к MikoPBX: {exc}")
        if not raw:
            return {}
        try:
            result = json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            raise MikoPBXError("MikoPBX вернул не JSON — проверьте адрес API и TLS.")
        if isinstance(result, dict) and result.get("success") is False:
            raise MikoPBXError(str(result.get("messages") or result.get("message") or "MikoPBX отклонил запрос"), status, result)
        return result

    @staticmethod
    def _data(result):
        if isinstance(result, dict) and "data" in result:
            return result["data"]
        return result

    @classmethod
    def _as_list(cls, result) -> list:
        data = cls._data(result)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("items", "records", "list", "rows"):
                if isinstance(data.get(key), list):
                    return data[key]
            for key in ("items", "records", "list"):
                val = data.get(key)
                if isinstance(val, dict):
                    for k2 in ("items", "records", "list", "rows"):
                        if isinstance(val.get(k2), list):
                            return val[k2]
            if data:
                return [data]
        return []

    def test_connection(self) -> dict:
        started = time.monotonic()
        errors = []
        candidates = [("/sysinfo", None), ("/extensions", {"limit": 1}), ("/incoming-routes", {"limit": 1}), ("/pbx-status", None)]
        for path, params in candidates:
            try:
                res = self._request("GET", path, params=params, timeout=8)
                info = self._data(res)
                out = {"ok": True, "endpoint": self.api_base + path, "latency_ms": int((time.monotonic() - started) * 1000)}
                if isinstance(info, dict):
                    for key in ("version", "system_version", "systemVersion", "name", "hostname"):
                        if isinstance(info.get(key), (str, int, float)):
                            out[key] = str(info[key])[:160]
                return out
            except MikoPBXError as exc:
                errors.append(f"{path}: {exc}")
                if exc.status not in (401, 403, 404, 405, 400):
                    break
        return {"ok": False, "error": errors[-1] if errors else "API недоступен", "latency_ms": int((time.monotonic() - started) * 1000)}

    def list_extensions(self) -> list:
        return self._as_list(self._request("GET", "/extensions", params={"limit": 1000}))

    def list_ivr_menus(self) -> list:
        return self._as_list(self._request("GET", "/ivr-menu", params={"limit": 1000}))

    def list_call_queues(self) -> list:
        return self._as_list(self._request("GET", "/call-queues", params={"limit": 1000}))

    def list_incoming_routes(self) -> list:
        return self._as_list(self._request("GET", "/incoming-routes", params={"limit": 1000}))

    def create_ivr(self, payload: dict):
        return self._request("POST", "/ivr-menu", payload)

    def update_ivr(self, resource_id: str, payload: dict):
        return self._request("PUT", f"/ivr-menu/{urllib.parse.quote(str(resource_id), safe='')}", payload)

    def create_queue(self, payload: dict):
        return self._request("POST", "/call-queues", payload)

    def update_queue(self, resource_id: str, payload: dict):
        return self._request("PUT", f"/call-queues/{urllib.parse.quote(str(resource_id), safe='')}", payload)

    def create_incoming_route(self, payload: dict):
        return self._request("POST", "/incoming-routes", payload)

    def update_incoming_route(self, resource_id, payload: dict):
        return self._request("PUT", f"/incoming-routes/{urllib.parse.quote(str(resource_id), safe='')}", payload)


# ── План обмена: визуальная схема → сущности MikoPBX ──────────────────────────

EXT_RE = re.compile(r"^[0-9A-Za-z_*#+.-]{1,40}$")
DID_RE = re.compile(r"(?:DID|Номер|number)\s*=\s*([+0-9*#]{2,32})", re.I)


def _plan_uniqid(prefix: str, config_id, node_id: str) -> str:
    digest = hashlib.sha1(f"{config_id}:{node_id}:{prefix}".encode("utf-8")).hexdigest()[:8].upper()
    return f"{prefix}-{digest}"


def _safe_name(text: str, limit: int = 90) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s[:limit] or "MIKOcfg"


def build_plan(graph: dict, config_id=0, config_name: str = "Схема", reserved_extensions=None,
               extension_start: int = 7500, baseline_meta: dict | None = None) -> dict:
    """Строит план сущностей MikoPBX из графа редактора.

    Поддерживаются IVR-меню, очереди, ссылки на внутренние номера и завершение
    вызова. Остальные типы блоков явно перечисляются в warnings — без скрытой
    потери данных.
    """
    nodes = graph.get("nodes") if isinstance(graph, dict) else []
    edges = graph.get("edges") if isinstance(graph, dict) else []
    nodes = [n for n in (nodes or []) if isinstance(n, dict) and isinstance(n.get("id"), str)]
    edges = [e for e in (edges or []) if isinstance(e, dict)]
    node_by_id = {n["id"]: n for n in nodes}
    meta = baseline_meta or {}
    reserved = {str(x) for x in (reserved_extensions or meta.get("extensions") or [])}
    for n in nodes:
        if n.get("type") == "extension":
            num = str((n.get("props") or {}).get("number") or "").strip()
            if num:
                reserved.add(num)
    prefix = f"MIKOcfg #{config_id}:"

    # Выделяем стабильные внутренние номера для IVR и очередей.
    next_ext = int(extension_start or 7500)
    ext_of: dict[str, str | None] = {}
    for n in nodes:
        ntype = n.get("type")
        if ntype in ("ivr", "queue"):
            while str(next_ext) in reserved:
                next_ext += 1
            ext_of[n["id"]] = str(next_ext)
            reserved.add(str(next_ext))
            next_ext += 1
        elif ntype == "extension":
            ext_of[n["id"]] = str((n.get("props") or {}).get("number") or "").strip() or None
        elif ntype == "hangup":
            ext_of[n["id"]] = "hangup"
        else:
            ext_of[n["id"]] = None

    warnings: list[str] = []
    warning_keys = set()

    def warn(key: str, text: str):
        if key not in warning_keys:
            warning_keys.add(key)
            warnings.append(text)

    def target_ext(node_id: str | None) -> str | None:
        if not node_id or node_id not in node_by_id:
            return None
        n = node_by_id[node_id]
        ntype = n.get("type")
        props = n.get("props") or {}
        if ntype in ("ivr", "queue"):
            return ext_of.get(node_id)
        if ntype == "extension":
            num = str(props.get("number") or "").strip()
            if not num:
                warn("empty-ext", "Внутренний номер без значения пропущен в плане обмена.")
                return None
            if meta.get("extensions") and num not in {str(x) for x in meta["extensions"]}:
                warn(f"ext-{num}", f"Внутренний номер {num} отсутствует в базовом образце MikoPBX — создайте его в АТС вручную.")
            return num
        if ntype == "hangup":
            return "hangup"
        if ntype == "playback":
            warn("playback", "Блоки «Голосовое сообщение» не создаются в MikoPBX автоматически: выберите звук в IVR-меню вручную.")
        elif ntype in ("condition", "timeout", "external"):
            warn(f"type-{ntype}", f"Блок типа «{ntype}» не преобразуется в сущность MikoPBX автоматически.")
        return None

    def first_edge(from_id: str, port: str | None = None):
        for e in edges:
            if e.get("from") == from_id and (port is None or str(e.get("fromPort")) == str(port)):
                return e
        return None

    ivr_resources = []
    queue_resources = []
    for n in nodes:
        ntype = n.get("type")
        nid = n["id"]
        props = n.get("props") or {}
        if ntype == "ivr":
            ext = ext_of[nid]
            actions = []
            items = props.get("items") if isinstance(props.get("items"), list) else []
            for it in items:
                if not isinstance(it, dict):
                    continue
                digits = str(it.get("key") or "").strip()
                if not re.fullmatch(r"[0-9#*]{1,10}", digits):
                    warn(f"digits-{nid}-{digits}", f"Пункт IVR «{digits or '—'}» пропущен: клавиша должна состоять из цифр, # или *.")
                    continue
                edge = first_edge(nid, digits)
                if not edge:
                    warn(f"ivr-nolink-{nid}-{digits}", f"В IVR-меню {nid} не подключён выход «{digits}» — действие не создано.")
                    continue
                te = target_ext(edge.get("to"))
                if not te:
                    warn(f"ivr-target-{nid}-{digits}", f"Для выхода IVR «{digits}» не найден поддерживаемый целевой блок MikoPBX.")
                    continue
                actions.append({"digits": digits, "extension": te})
            if not actions:
                warn(f"ivr-empty-{nid}", f"IVR-меню {nid} не содержит действий, совместимых с MikoPBX.")
            ivr_resources.append({
                "id": _plan_uniqid("IVR", config_id, nid),
                "name": _safe_name(f"IVR: {config_name} · {nid}"),
                "extension": ext,
                "description": f"{prefix} {nid}",
                "timeout": 7,
                "timeout_extension": "hangup",
                "number_of_repeat": 3,
                "allow_enter_any_internal_extension": False,
                "actions": actions,
            })
        elif ntype == "queue":
            ext = ext_of[nid]
            try:
                timeout = int(props.get("timeout") or 45)
            except Exception:
                timeout = 45
            timeout = max(1, min(7200, timeout))
            edge = first_edge(nid, "out")
            te = target_ext(edge.get("to")) if edge else None
            if not te:
                te = "hangup"
                warn(f"queue-target-{nid}", f"У очереди {nid} нет поддерживаемого следующего шага — при тайм-ауте вызов завершится (hangup).")
            strategy = "rrmemory" if str(props.get("strategy")) == "roundrobin" else "ringall"
            name = _safe_name(props.get("name") or f"Очередь {nid}", 90)
            warn(f"queue-members-{nid}", f"Очередь «{name}» создаётся без участников: назначьте операторов в MikoPBX после импорта.")
            queue_resources.append({
                "id": _plan_uniqid("QUEUE", config_id, nid),
                "name": name,
                "extension": ext,
                "strategy": strategy,
                "seconds_to_ring_each_member": "15",
                "timeout_to_redirect_to_extension": timeout,
                "timeout_extension": te,
                "redirect_to_extension_if_unanswered": te,
                "redirect_to_extension_if_empty": te,
                "members": [],
                "description": f"{prefix} {nid}",
            })

    # Входящие маршруты из условия «DID = ...» сразу после start.
    incoming_routes = []
    converted_conditions: set[str] = set()
    start = next((n for n in nodes if n.get("type") == "start"), None)
    entry_extension = None
    if start:
        first = first_edge(start["id"], "out")
        if first:
            target_node = node_by_id.get(first.get("to")) or {}
            if target_node.get("type") == "condition":
                cond_text = str((target_node.get("props") or {}).get("condition") or "")
                m = DID_RE.search(cond_text)
                yes_edge = first_edge(target_node["id"], "yes")
                yes_ext = target_ext(yes_edge.get("to")) if yes_edge else None
                if m and yes_ext:
                    priority = 1
                    incoming_routes.append({
                        "rulename": _safe_name(f"{config_name} · DID {m.group(1)}"),
                        "number": m.group(1), "providerid": "none", "priority": priority,
                        "timeout": 120, "extension": yes_ext, "action": "", "audio_message_id": "",
                        "note": f"{prefix} {target_node['id']}",
                    })
                    converted_conditions.add(target_node["id"])
                    entry_extension = yes_ext
                else:
                    warn("condition-route", "Условие не преобразовано во входящий маршрут: поддерживается только «DID = <номер>» с подключённой веткой «Да».")
            else:
                entry_extension = target_ext(first.get("to"))
                if not entry_extension:
                    warn("start-entry", "От входящего звонка нет перехода к поддерживаемому блоку MikoPBX.")

    for n in nodes:
        ntype = n.get("type")
        if ntype in ("ivr", "queue", "extension", "hangup", "start"):
            continue
        if ntype == "playback":
            warn("playback", "Блоки «Голосовое сообщение» не создаются в MikoPBX автоматически: выберите звук в IVR-меню вручную.")
        elif ntype == "condition" and n.get("id") in converted_conditions:
            continue
        elif ntype in ("condition", "external", "timeout"):
            warn(f"type-{ntype}", f"Блок типа «{ntype}» не преобразуется в сущность MikoPBX автоматически.")

    all_actions = [a["extension"] for r in ivr_resources for a in r["actions"]]
    all_targets = [r["timeout_extension"] for r in queue_resources] + all_actions + [r["extension"] for r in incoming_routes]
    references = sorted({x for x in all_targets if x and x not in ("hangup",) and not any(x == r["extension"] for r in ivr_resources + queue_resources)})
    return {
        "format": "mikopbx-plan/1", "generated_at": _now(),
        "source": {"app": "MIKOcfg", "version": __version__, "config_id": config_id, "config_name": config_name},
        "entry_extension": entry_extension,
        "resources": {"ivr_menus": ivr_resources, "call_queues": queue_resources, "incoming_routes": incoming_routes},
        "references": {"extensions": references, "system_extensions": ["hangup"]},
        "warnings": warnings,
        "stats": {"ivr_menus": len(ivr_resources), "call_queues": len(queue_resources),
                  "incoming_routes": len(incoming_routes), "warnings": len(warnings)},
    }


# ── Импорт и разбор образца резервной копии MikoPBX ───────────────────────────

REQUIRED_TABLES = ("m_Extensions", "m_IvrMenu", "m_IvrMenuActions", "m_CallQueues",
                   "m_CallQueueMembers", "m_IncomingRoutingTable")


def _bytes_to_sql(raw: bytes, where: str = "") -> str:
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    if raw[:16] == b"SQLite format 3\x00":
        tmp = tempfile.NamedTemporaryFile(delete=False)
        try:
            tmp.write(raw)
            tmp.close()
            con = sqlite3.connect(tmp.name)
            try:
                return "\n".join(con.iterdump()) + "\n"
            finally:
                con.close()
        finally:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1251", "replace")
    if "CREATE TABLE" not in text.upper():
        raise ValueError(f"В файле {where or 'образца'} не найден SQL-дамп или база MikoPBX.")
    return text.replace("\r\n", "\n")


def parse_baseline_file(path: str, filename: str = "") -> str:
    """Извлекает SQL-дамп настроек MikoPBX из tar/zip/gz/sql/бинарной SQLite-базы."""
    lower = (filename or path).lower()
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if name.lstrip("/").lower().endswith("cf/conf/mikopbx.db"):
                    return _bytes_to_sql(zf.read(name), name)
        raise ValueError("В ZIP-архиве не найден cf/conf/mikopbx.db.")
    if tarfile.is_tarfile(path):
        with tarfile.open(path, "r:*") as tf:
            member = None
            for m in tf.getmembers():
                if m.isfile() and m.name.lstrip("/").lower().endswith("cf/conf/mikopbx.db"):
                    member = m
                    break
            if not member:
                raise ValueError("В TAR-архиве не найден cf/conf/mikopbx.db — это не резервная копия MikoPBX?")
            if member.size > 64 * 1024 * 1024:
                raise ValueError("Дамп mikopbx.db в архиве слишком большой.")
            return _bytes_to_sql(tf.extractfile(member).read(), member.name)
    if os.path.getsize(path) > 64 * 1024 * 1024:
        raise ValueError("Файл больше 64 МБ не похож на SQL-дамп настроек.")
    with open(path, "rb") as fh:
        return _bytes_to_sql(fh.read(), filename or os.path.basename(path))


def analyze_baseline(sql_text: str) -> dict:
    con = sqlite3.connect(":memory:")
    try:
        try:
            con.executescript(sql_text)
        except sqlite3.Error as exc:
            raise ValueError(f"SQL-дамп MikoPBX не загружается: {exc}")
        con.row_factory = sqlite3.Row
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = [t for t in REQUIRED_TABLES if t not in tables]
        if missing:
            raise ValueError("В дампе отсутствуют таблицы MikoPBX: " + ", ".join(missing))
        extensions = [str(r[0]) for r in con.execute("SELECT number FROM m_Extensions")]
        ext_types = {str(r[0]): int(r[1]) for r in con.execute("SELECT type, COUNT(*) FROM m_Extensions GROUP BY type")}
        sounds = [str(r[0]) for r in con.execute("SELECT name FROM m_SoundFiles") if r[0]]
        counts = {}
        for table in REQUIRED_TABLES:
            try:
                counts[table] = int(con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
            except sqlite3.Error:
                counts[table] = 0
        return {
            "tables_count": len(tables), "extensions": sorted(set(extensions)), "extension_types": ext_types,
            "sound_files": sounds[:500], "routing_counts": counts,
            "has_ivr": counts.get("m_IvrMenu", 0) > 0, "has_queues": counts.get("m_CallQueues", 0) > 0,
        }
    finally:
        con.close()


# ── Генерация файла импорта MikoPBX ───────────────────────────────────────────

def _tar_add_bytes(tf: tarfile.TarFile, name: str, data: bytes | str, mtime: int):
    raw = data.encode("utf-8") if isinstance(data, str) else data
    info = tarfile.TarInfo(name)
    info.size = len(raw)
    info.mtime = mtime
    info.mode = 0o644
    info.uid = 0
    info.gid = 0
    info.uname = "root"
    info.gname = "root"
    tf.addfile(info, io.BytesIO(raw))


def _apply_plan_to_sqlite(con: sqlite3.Connection, plan: dict, config_id) -> dict:
    prefix = f"MIKOcfg #{config_id}:%"
    con.row_factory = sqlite3.Row
    # Убираем ранее созданные этим конфигом сущности (повторный экспорт идемпотентен).
    old_ivrs = con.execute("SELECT uniqid, extension FROM m_IvrMenu WHERE description LIKE ?", (prefix,)).fetchall()
    old_queues = con.execute("SELECT uniqid, extension FROM m_CallQueues WHERE description LIKE ?", (prefix,)).fetchall()
    old_routes = con.execute("SELECT id FROM m_IncomingRoutingTable WHERE note LIKE ?", (prefix,)).fetchall()
    for r in old_ivrs:
        con.execute("DELETE FROM m_IvrMenuActions WHERE ivr_menu_id = ?", (r["uniqid"],))
        con.execute("DELETE FROM m_Extensions WHERE number = ? AND type = 'IVR MENU'", (r["extension"],))
        con.execute("DELETE FROM m_IvrMenu WHERE uniqid = ?", (r["uniqid"],))
    for r in old_queues:
        con.execute("DELETE FROM m_CallQueueMembers WHERE queue = ?", (r["uniqid"],))
        con.execute("DELETE FROM m_Extensions WHERE number = ? AND type = 'QUEUE'", (r["extension"],))
        con.execute("DELETE FROM m_CallQueues WHERE uniqid = ?", (r["uniqid"],))
    for r in old_routes:
        con.execute("DELETE FROM m_IncomingRoutingTable WHERE id = ?", (r["id"],))

    resources = plan.get("resources", {})
    stats = {"ivr_menus": 0, "call_queues": 0, "incoming_routes": 0, "actions": 0}
    for ivr in resources.get("ivr_menus", []):
        ext = str(ivr.get("extension") or "")
        if not ext:
            continue
        if con.execute("SELECT 1 FROM m_Extensions WHERE number = ?", (ext,)).fetchone():
            continue
        con.execute("INSERT INTO m_Extensions(number, type, callerid, userid, show_in_phonebook, public_access, is_general_user_number) VALUES(?,?,?,?,?,?,?)",
                    (ext, "IVR MENU", ivr.get("name", "")[:100], None, "1", "1", "0"))
        con.execute("INSERT INTO m_IvrMenu(uniqid, extension, audio_message_id, name, timeout, timeout_extension, allow_enter_any_internal_extension, number_of_repeat, description) VALUES(?,?,?,?,?,?,?,?,?)",
                    (ivr["id"], ext, ivr.get("audio_message_id") or "", ivr.get("name", "")[:255], int(ivr.get("timeout") or 7),
                     ivr.get("timeout_extension") or "hangup", "1" if ivr.get("allow_enter_any_internal_extension") else "0",
                     int(ivr.get("number_of_repeat") or 3), ivr.get("description", "")[:500]))
        for action in ivr.get("actions", []):
            con.execute("INSERT INTO m_IvrMenuActions(ivr_menu_id, digits, extension) VALUES(?,?,?)",
                        (ivr["id"], str(action["digits"]), str(action["extension"])))
            stats["actions"] += 1
        stats["ivr_menus"] += 1

    for q in resources.get("call_queues", []):
        ext = str(q.get("extension") or "")
        if not ext:
            continue
        if con.execute("SELECT 1 FROM m_Extensions WHERE number = ?", (ext,)).fetchone():
            continue
        con.execute("INSERT INTO m_Extensions(number, type, callerid, userid, show_in_phonebook, public_access, is_general_user_number) VALUES(?,?,?,?,?,?,?)",
                    (ext, "QUEUE", q.get("name", "")[:100], None, "1", "1", "0"))
        con.execute(
            "INSERT INTO m_CallQueues(uniqid, name, extension, strategy, seconds_to_ring_each_member, seconds_for_wrapup, recive_calls_while_on_a_call, caller_hear, announce_position, announce_hold_time, timeout_to_redirect_to_extension, timeout_extension, redirect_to_extension_if_unanswered, redirect_to_extension_if_empty, description) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (q["id"], q.get("name", "")[:100], ext, q.get("strategy", "ringall"), str(q.get("seconds_to_ring_each_member") or "15"),
             int(q.get("seconds_for_wrapup") or 0), "0", "ringing", 0, 0, int(q.get("timeout_to_redirect_to_extension") or 45),
             q.get("timeout_extension") or "hangup", q.get("redirect_to_extension_if_unanswered") or q.get("timeout_extension") or "hangup",
             q.get("redirect_to_extension_if_empty") or q.get("timeout_extension") or "hangup", q.get("description", "")[:500]),
        )
        for member in q.get("members", []):
            if isinstance(member, dict) and member.get("extension"):
                con.execute("INSERT INTO m_CallQueueMembers(queue, extension, priority) VALUES(?,?,?)",
                            (q["id"], str(member["extension"]), int(member.get("priority") or 0)))
        stats["call_queues"] += 1

    for route in resources.get("incoming_routes", []):
        con.execute(
            "INSERT INTO m_IncomingRoutingTable(rulename, number, extension, provider, priority, timeout, action, note, audio_message_id) VALUES(?,?,?,?,?,?,?,?,?)",
            (route.get("rulename", "")[:100], str(route.get("number") or ""), str(route.get("extension") or ""),
             route.get("providerid") or "none", int(route.get("priority") or 1), int(route.get("timeout") or 120),
             route.get("action") or "", route.get("note", "")[:1024], route.get("audio_message_id") or None),
        )
        stats["incoming_routes"] += 1
    con.commit()
    return stats


def generate_mikopbx_backup(sql_baseline: str, plan: dict, config_id, config_name: str) -> tuple[bytes, str, dict]:
    con = sqlite3.connect(":memory:")
    try:
        con.executescript(sql_baseline)
        stats = _apply_plan_to_sqlite(con, plan, config_id)
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise ValueError("Не удалось собрать целостный дамп MikoPBX: " + str(integrity))
        sql_dump = "\n".join(con.iterdump()) + "\n"
    finally:
        con.close()

    backup_id = f"backup_{int(time.time())}"
    mtime = int(time.time())
    now = _now()
    base_dir = f"/storage/usbdisk1/mikopbx/backup/{backup_id}"
    config_json = json.dumps({"backup-config": "1", "backup-cdr": "0", "backup-records": "0", "backup-sound-files": "0", "dirrty": "0"}, separators=(",", ":"))
    flist = "backup-config:/cf/conf/mikopbx.db\n"
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.GNU_FORMAT) as tf:
        _tar_add_bytes(tf, "/cf/conf/mikopbx.db", sql_dump, mtime)
        _tar_add_bytes(tf, f"{base_dir}/flist.txt", flist, mtime)
        _tar_add_bytes(tf, f"{base_dir}/config.json", config_json, mtime)
        _tar_add_bytes(tf, f"{base_dir}/progress.txt", "1/1\n", mtime)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(config_name))[:40].strip("_") or f"config{config_id}"
    filename = f"mikopbx-import-{safe}-{stamp}.tar"
    return out.getvalue(), filename, {**stats, "baseline_backup_id": backup_id, "generated_at": now}


# ── REST: отправка плана и выгрузка схемы из MikoPBX ─────────────────────────

def _find_existing(items: list, resource: dict, by_rule=False):
    for item in items:
        if not isinstance(item, dict):
            continue
        if not by_rule and (str(item.get("id")) == str(resource.get("id")) or str(item.get("extension")) == str(resource.get("extension"))):
            return item
        if by_rule and (str(item.get("number")) == str(resource.get("number")) and (str(item.get("rulename")) == str(resource.get("rulename")) or str(item.get("note")) == str(resource.get("note")))):
            return item
    return None


def push_plan(client: MikoPBXClient, plan: dict) -> dict:
    """Создаёт/обновляет сущности плана через REST API v3. Возвращает отчёт."""
    result = {"created": 0, "updated": 0, "failed": 0, "errors": [], "items": []}
    try:
        existing_ivrs = client.list_ivr_menus()
    except MikoPBXError:
        existing_ivrs = []
    try:
        existing_queues = client.list_call_queues()
    except MikoPBXError:
        existing_queues = []
    try:
        existing_routes = client.list_incoming_routes()
    except MikoPBXError:
        existing_routes = []

    def apply(kind, resource, existing, create, update, route=False):
        try:
            found = _find_existing(existing, resource, by_rule=route)
            if found:
                rid = found.get("id")
                update(rid, resource)
                result["updated"] += 1
                result["items"].append({"kind": kind, "action": "updated", "id": str(rid)})
            else:
                res = create(resource)
                data = MikoPBXClient._data(res)
                rid = data.get("id") if isinstance(data, dict) else None
                result["created"] += 1
                result["items"].append({"kind": kind, "action": "created", "id": str(rid or "")})
        except MikoPBXError as exc:
            result["failed"] += 1
            result["errors"].append({"kind": kind, "name": resource.get("name") or resource.get("rulename"), "error": str(exc)})

    resources = plan.get("resources", {})
    for r in resources.get("ivr_menus", []):
        apply("ivr_menu", r, existing_ivrs, client.create_ivr, client.update_ivr)
    for r in resources.get("call_queues", []):
        apply("call_queue", r, existing_queues, client.create_queue, client.update_queue)
    for r in resources.get("incoming_routes", []):
        apply("incoming_route", r, existing_routes, client.create_incoming_route, client.update_incoming_route, route=True)
    return result


def pull_graph_from_mikopbx(client: MikoPBXClient) -> tuple[dict, dict]:
    """Строит редактируемую схему MIKOcfg по текущим IVR, очередям и маршрутам MikoPBX."""
    ivrs = client.list_ivr_menus()
    queues = client.list_call_queues()
    routes = client.list_incoming_routes()
    try:
        exts = client.list_extensions()
    except MikoPBXError:
        exts = []
    nodes, edges = [], []
    node_by_ext: dict[str, dict] = {}
    used_numbers, used_keys = set(), set()

    def add_node(ntype, props, col, row, preferred_id=None):
        nid = preferred_id or f"n{len(nodes) + 1}"
        base = nid
        k = 2
        while nid in used_keys:
            nid = f"{base}_{k}"; k += 1
        used_keys.add(nid)
        n = {"id": nid, "type": ntype, "x": 20 + col * 330, "y": 30 + row * 190, "props": props}
        nodes.append(n)
        return n

    start = add_node("start", {}, 0, 0, "n_start")
    # Сначала очереди и IVR — у них есть собственные extension-номера.
    for q in queues:
        if not isinstance(q, dict) or not q.get("extension"):
            continue
        try:
            timeout = int(q.get("timeout_to_redirect_to_extension") or q.get("seconds_to_ring_each_member") or 45)
        except Exception:
            timeout = 45
        n = add_node("queue", {"name": str(q.get("name") or "Очередь")[:60], "timeout": timeout,
                               "strategy": "roundrobin" if q.get("strategy") == "rrmemory" else "ringall"},
                     1, len(node_by_ext) % 6)
        node_by_ext[str(q["extension"])] = n
        used_numbers.add(str(q["extension"]))
    for ivr in ivrs:
        if not isinstance(ivr, dict) or not ivr.get("extension"):
            continue
        raw_actions = ivr.get("actions") if isinstance(ivr.get("actions"), list) else []
        items = []
        for a in raw_actions:
            if isinstance(a, dict) and a.get("digits") is not None:
                items.append({"key": str(a.get("digits")), "label": str(a.get("extension") or "Действие")[:60]})
            elif isinstance(a, dict) and a.get("digits") is None:
                items.append({"key": str(a.get("digits") or ""), "label": str(a.get("represent") or "Действие")[:60]})
        if not items:
            items = [{"key": "1", "label": "Нет действий"}]
        n = add_node("ivr", {"items": items}, 1, len(used_numbers) % 6 + 2)
        node_by_ext[str(ivr["extension"])] = n
        used_numbers.add(str(ivr["extension"]))

    def ensure_target(ext_number: str | None):
        if not ext_number:
            return None
        e = str(ext_number)
        if e in node_by_ext:
            return node_by_ext[e]
        if e in ("hangup", "busy", "did2user", "voicemail"):
            n = add_node("hangup", {}, 3, len(used_keys) % 5)
            node_by_ext[e] = n
            return n
        ext_info = next((x for x in exts if isinstance(x, dict) and str(x.get("number")) == e), {})
        name = str(ext_info.get("callerid") or ext_info.get("name") or ext_info.get("represent") or "Из MikoPBX")
        name = re.sub(r"<[^>]+>", " ", name)
        name = re.sub(r"\s+", " ", name).strip()[:80] or "Из MikoPBX"
        n = add_node("extension", {"number": e, "fullName": name}, 2, len(used_keys) % 6)
        node_by_ext[e] = n
        return n

    # Связи IVR → цели действий
    for ivr in ivrs:
        if not isinstance(ivr, dict) or not ivr.get("extension"):
            continue
        src = node_by_ext.get(str(ivr["extension"]))
        if not src:
            continue
        for a in ivr.get("actions") if isinstance(ivr.get("actions"), list) else []:
            if not isinstance(a, dict):
                continue
            digits = str(a.get("digits") or "").strip()
            target = ensure_target(a.get("extension"))
            if src and digits and target:
                edges.append({"id": f"e{len(edges)+1}", "from": src["id"], "fromPort": digits, "to": target["id"], "toPort": "in"})
    # Связи очередей → тайм-аут/перенаправление
    for q in queues:
        if not isinstance(q, dict) or not q.get("extension"):
            continue
        src = node_by_ext.get(str(q["extension"]))
        target_ext = q.get("redirect_to_extension_if_unanswered") or q.get("timeout_extension") or q.get("redirect_to_extension_if_empty")
        target = ensure_target(target_ext)
        if src and target:
            edges.append({"id": f"e{len(edges)+1}", "from": src["id"], "fromPort": "out", "to": target["id"], "toPort": "in"})

    # Вход из первого активного входящего маршрута (самый высокий приоритет).
    real_routes = [r for r in routes if isinstance(r, dict) and r.get("extension") and str(r.get("action") or "") != "busy"]
    real_routes.sort(key=lambda r: int(r.get("priority") or 0))
    entry_ext = str(real_routes[0].get("extension")) if real_routes else ""
    if not entry_ext:
        # Нет входящих маршрутов — вешаем старт на первый IVR/очередь, если они есть.
        first = next((n for n in nodes if n["type"] in ("ivr", "queue")), None)
        if first:
            edges.insert(0, {"id": f"e{len(edges)+1}", "from": start["id"], "fromPort": "out", "to": first["id"], "toPort": "in"})
    else:
        target = ensure_target(entry_ext)
        if target:
            edges.insert(0, {"id": f"e{len(edges)+1}", "from": start["id"], "fromPort": "out", "to": target["id"], "toPort": "in"})

    # Перенумеровываем рёбра и убираем возможные дубли одного выхода.
    seen_ports, clean_edges = set(), []
    for e in edges:
        key = (e["from"], e["fromPort"])
        if key in seen_ports:
            continue
        seen_ports.add(key)
        e["id"] = f"e{len(clean_edges)+1}"
        clean_edges.append(e)
    _layout_pulled_graph(nodes, clean_edges)
    info = {"ivr_menus": len(ivrs), "call_queues": len(queues), "incoming_routes": len(routes), "extensions": len(exts),
            "entry_extension": entry_ext, "nodes": len(nodes), "edges": len(clean_edges)}
    return {"version": 1, "nodes": nodes, "edges": clean_edges}, info


def _layout_pulled_graph(nodes: list[dict], edges: list[dict]) -> None:
    """Раскладывает импортированную схему слоями от start, чтобы связи не прятались под блоками."""
    if not nodes:
        return
    by_id = {n["id"]: n for n in nodes}
    adjacency = {n["id"]: [] for n in nodes}
    for e in edges:
        a, b = e.get("from"), e.get("to")
        if a in adjacency and b in adjacency:
            adjacency[a].append(b)
            adjacency[b].append(a)
    placed = set()
    positions: dict[str, tuple[int, int]] = {}
    occupied_rows: dict[int, int] = {}

    def breadth_first(seed: str, base_col: int) -> int:
        queue = deque([(seed, 0)])
        local_depths = {seed: 0}
        max_depth = 0
        while queue:
            nid, depth = queue.popleft()
            if nid in placed:
                continue
            placed.add(nid)
            col = base_col + depth
            row = occupied_rows.get(col, 0)
            positions[nid] = (col, row)
            occupied_rows[col] = row + 1
            max_depth = max(max_depth, depth)
            for neighbour in adjacency[nid]:
                if neighbour not in placed and neighbour not in local_depths:
                    local_depths[neighbour] = depth + 1
                    queue.append((neighbour, depth + 1))
        return base_col + max_depth + 1

    start_id = next((n["id"] for n in nodes if n.get("type") == "start"), nodes[0]["id"])
    next_col = breadth_first(start_id, 0)
    for n in nodes:
        if n["id"] not in placed:
            next_col = breadth_first(n["id"], next_col + 1)
    for n in nodes:
        col, row = positions.get(n["id"], (0, 0))
        n["x"] = 20 + col * 330
        n["y"] = 30 + row * 195
