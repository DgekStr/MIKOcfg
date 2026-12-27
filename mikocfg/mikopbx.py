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
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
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
            detail = self._error_text(err_payload) if isinstance(err_payload, dict) else ""
            message = f"HTTP {exc.code}" + (f": {detail[:500]}" if detail else "")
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
        if isinstance(result, dict) and (result.get("success") is False or result.get("result") is False):
            detail = self._error_text(result) or "MikoPBX отклонил запрос"
            raise MikoPBXError(detail, status, result)
        return result

    @staticmethod
    def _error_text(payload) -> str:
        """Достаёт человекочитаемый текст ошибки из ответа MikoPBX v3."""
        if not isinstance(payload, dict):
            return ""
        msgs = payload.get("messages") or payload.get("message") or payload.get("error")
        if isinstance(msgs, dict):
            msgs = msgs.get("error") or msgs.get("messages") or msgs
        if isinstance(msgs, (list, tuple)):
            return "; ".join(str(x).strip() for x in msgs if str(x).strip())
        return str(msgs or "").strip()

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
        # В MikoPBX 2026.11+ ресурсы sysinfo/pbx-status не поддерживают getList:
        # без явного custom method API отвечает HTTP 422 «Unknown action - getList».
        candidates = [
            ("/sysinfo:getInfo", None),
            ("/extensions", {"limit": 1}),
            ("/incoming-routes", {"limit": 1}),
            ("/pbx-status:getActiveCalls", None),
        ]
        for path, params in candidates:
            try:
                res = self._request("GET", path, params=params, timeout=8)
                info = self._data(res)
                out = {"ok": True, "endpoint": self.api_base + path, "latency_ms": int((time.monotonic() - started) * 1000)}
                if isinstance(info, dict):
                    for key in ("version", "system_version", "systemVersion", "name", "hostname"):
                        if isinstance(info.get(key), (str, int, float)):
                            out[key] = str(info[key])[:160]
                    # Реальный sysinfo:getInfo возвращает текстовый отчёт в поле content.
                    content = info.get("content")
                    if isinstance(content, str) and "version" not in out:
                        m = re.search(r"PBXVersion[\s\S]{0,400}?\n\s*([0-9][0-9A-Za-z._-]{0,63})", content)
                        if m:
                            out["version"] = m.group(1)
                return out
            except MikoPBXError as exc:
                errors.append(f"{path}: {exc}")
                # Нет смысла перебирать остальные ресурсы, если станция недоступна
                # или вернула серверную ошибку. 4xx (кроме 401/403) могут означать
                # лишь неподходящий метод/ресурс для конкретной версии API.
                if exc.status is None or exc.status >= 500:
                    break
        return {"ok": False, "error": errors[-1] if errors else "API недоступен", "latency_ms": int((time.monotonic() - started) * 1000)}

    def list_extensions(self) -> list:
        return self._as_list(self._request("GET", "/extensions", params={"limit": 1000}))

    def list_ivr_menus(self) -> list:
        return self._as_list(self._request("GET", "/ivr-menu", params={"limit": 1000}))

    def get_ivr_menu(self, resource_id) -> dict:
        data = self._data(self._request("GET", f"/ivr-menu/{urllib.parse.quote(str(resource_id), safe='')}"))
        return data if isinstance(data, dict) else {}

    def list_call_queues(self) -> list:
        return self._as_list(self._request("GET", "/call-queues", params={"limit": 1000}))

    def get_call_queue(self, resource_id) -> dict:
        data = self._data(self._request("GET", f"/call-queues/{urllib.parse.quote(str(resource_id), safe='')}"))
        return data if isinstance(data, dict) else {}

    def list_incoming_routes(self) -> list:
        return self._as_list(self._request("GET", "/incoming-routes", params={"limit": 1000}))

    def get_incoming_route(self, resource_id) -> dict:
        data = self._data(self._request("GET", f"/incoming-routes/{urllib.parse.quote(str(resource_id), safe='')}"))
        return data if isinstance(data, dict) else {}

    def list_outwork_times(self) -> list:
        return self._as_list(self._request("GET", "/off-work-times", params={"limit": 1000}))

    def get_outwork_time(self, resource_id) -> dict:
        data = self._data(self._request("GET", f"/off-work-times/{urllib.parse.quote(str(resource_id), safe='')}"))
        return data if isinstance(data, dict) else {}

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

    def create_outwork_time(self, payload: dict):
        return self._request("POST", "/off-work-times", payload)

    def update_outwork_time(self, resource_id, payload: dict):
        return self._request("PATCH", f"/off-work-times/{urllib.parse.quote(str(resource_id), safe='')}", payload)

    # ── Журнал звонков и записи (CDR API v3) ─────────────────────────────────
    def list_calls(self, params: dict | None = None) -> dict:
        """Возвращает ``{records, pagination}`` журнала звонков с учётом фильтров."""
        clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        data = self._data(self._request("GET", "/cdr", params=clean))
        if isinstance(data, dict):
            records = data.get("records")
            return {"records": records if isinstance(records, list) else [], "pagination": data.get("pagination") or {}}
        return {"records": self._as_list(data), "pagination": {}}

    def get_call(self, record_id) -> dict:
        data = self._data(self._request("GET", f"/cdr/{urllib.parse.quote(str(record_id), safe='')}"))
        if isinstance(data, dict):
            return data
        raise MikoPBXError("MikoPBX вернул некорректную запись журнала звонков.")

    def get_call_metadata(self) -> dict:
        data = self._data(self._request("GET", "/cdr:getMetadata"))
        return data if isinstance(data, dict) else {}

    def get_call_stats_by_provider(self, date_from: str, date_to: str, provider: str = "") -> list:
        params = {"dateFrom": date_from, "dateTo": date_to}
        if provider:
            params["provider"] = provider
        return self._as_list(self._request("GET", "/cdr:getStatsByProvider", params=params))

    def fetch_call_recording(self, playback_url: str, download: bool = False, timeout: int | None = None) -> tuple[bytes, str]:
        """Скачивает запись по временной ссылке MikoPBX.

        Ссылка приходит в CDR-записи (``playback_url``/``download_url``) и содержит
        одноразовый токен. Принимаем только относительные URL CDR-контроллера этой
        же станции, чтобы исключить SSRF через подменённый ответ API.
        """
        parsed = urllib.parse.urlsplit(str(playback_url or "").strip())
        marker = "/pbxcore/api/v3/"
        resource = parsed.path.split(marker, 1)[1] if marker in parsed.path else ""
        allowed = "cdr:download" if download else "cdr:playback"
        if parsed.scheme or parsed.netloc or resource != allowed:
            raise MikoPBXError("MikoPBX вернул некорректную ссылку на запись звонка.")
        token = (urllib.parse.parse_qs(parsed.query).get("token") or [""])[0]
        if not re.fullmatch(r"[0-9A-Za-z_-]{16,128}", token):
            raise MikoPBXError("MikoPBX не передал токен доступа к записи звонка.")
        url = self.api_base + "/" + resource + "?" + urllib.parse.urlencode({"token": token})
        req = urllib.request.Request(url, method="GET", headers={"Accept": "audio/*, application/octet-stream, */*", "User-Agent": USER_AGENT})
        limit = 100 * 1024 * 1024
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout, context=self.ssl_context) as resp:
                raw = resp.read(limit + 1)
                content_type = resp.headers.get_content_type() or "application/octet-stream"
        except urllib.error.HTTPError as exc:
            raw = exc.read(8000)
            try:
                payload = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                payload = None
            detail = self._error_text(payload) if isinstance(payload, dict) else ""
            raise MikoPBXError(f"HTTP {exc.code}" + (f": {detail[:500]}" if detail else ""), exc.code, payload)
        except urllib.error.URLError as exc:
            raise MikoPBXError(f"Нет связи с MikoPBX: {exc.reason}")
        except Exception as exc:
            raise MikoPBXError(f"Ошибка загрузки записи звонка: {exc}")
        if len(raw) > limit:
            raise MikoPBXError("Запись звонка слишком большая (более 100 МБ).")
        if not raw:
            raise MikoPBXError("MikoPBX вернул пустой файл записи.")
        if "json" in content_type.lower() or raw.lstrip()[:1] == b"{":
            try:
                payload = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                payload = None
            if isinstance(payload, dict) and (payload.get("result") is False or payload.get("success") is False):
                raise MikoPBXError(self._error_text(payload) or "MikoPBX отклонил загрузку записи звонка.", 502, payload)
        return raw, content_type


# ── План обмена: визуальная схема → сущности MikoPBX ──────────────────────────

EXT_RE = re.compile(r"^[0-9A-Za-z_*#+.-]{1,40}$")
DID_RE = re.compile(r"(?:DID|Номер|number)\s*=\s*([+0-9*#]{2,32})", re.I)
QUEUE_STRATEGIES = ("ringall", "leastrecent", "fewestcalls", "random", "rrmemory", "linear", "linear_progressive")
# Поля очередей MikoPBX, которые не выводятся отдельными блоками конструктора,
# но должны переживать импорт и обратное применение без сброса к значениям по умолчанию.
QUEUE_EXTRA_FIELDS = (
    "seconds_for_wrapup", "recive_calls_while_on_a_call", "announce_position", "announce_hold_time",
    "caller_hear", "periodic_announce_frequency", "number_unanswered_calls_to_redirect",
    "number_repeat_unanswered_to_redirect", "callerid_prefix", "redirect_to_extension_if_repeat_exceeded",
    "periodic_announce_sound_id", "moh_sound_id",
)


def _queue_strategy(value: str | None) -> str:
    text = str(value or "ringall").strip().lower()
    if text == "roundrobin":  # значение из старых схем MIKOcfg и UI
        return "rrmemory"
    return text if text in QUEUE_STRATEGIES else "ringall"


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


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
    claimed_sources: set[str] = set()
    claimed_source_ids: set[str] = set()
    for n in nodes:
        ntype = n.get("type")
        if ntype in ("ivr", "queue"):
            source_ext = str((n.get("props") or {}).get("sourceExtension") or "").strip()
            if source_ext and source_ext not in claimed_sources:
                # Импортированная из MikoPBX схема должна обновлять те же сущности,
                # а не создавать дубли с новыми номерами.
                ext_of[n["id"]] = source_ext
                reserved.add(source_ext)
                claimed_sources.add(source_ext)
            else:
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
            timeout_edge = first_edge(nid, "timeout")
            timeout_ext = target_ext(timeout_edge.get("to")) if timeout_edge else None
            if not timeout_ext:
                timeout_ext = str(props.get("timeoutExtension") or "").strip() or None
            if not timeout_ext:
                timeout_ext = "hangup"
            if not actions and not timeout_edge and not str(props.get("timeoutExtension") or "").strip():
                warn(f"ivr-empty-{nid}", f"IVR-меню {nid} не содержит действий, совместимых с MikoPBX.")
            try:
                timeout = int(props.get("timeout") if props.get("timeout") not in (None, "") else 7)
            except Exception:
                timeout = 7
            timeout = max(1, min(7200, timeout))
            repeat_value = props.get("numberOfRepeat")
            try:
                repeat = int(repeat_value if repeat_value not in (None, "") else 3)
            except Exception:
                repeat = 3
            repeat = max(0, min(100, repeat))
            source_id = str(props.get("sourceId") or "").strip()
            imported = bool(source_id or props.get("sourceExtension"))
            source_description = str(props.get("sourceDescription") or "").strip()
            if imported:
                description = source_description[:500]
            else:
                description = (f"{prefix} {source_description}" if source_description else f"{prefix} {nid}")[:500]
            resource_id = source_id if source_id and source_id not in claimed_source_ids else _plan_uniqid("IVR", config_id, nid)
            if source_id:
                claimed_source_ids.add(source_id)
            ivr_resources.append({
                "id": resource_id,
                "name": _safe_name(props.get("sourceName") or f"IVR: {config_name} · {nid}", 200),
                "extension": ext,
                "description": description,
                "timeout": timeout,
                "timeout_extension": timeout_ext,
                "number_of_repeat": repeat,
                "allow_enter_any_internal_extension": _truthy(props.get("allowEnterAny")),
                "audio_message_id": str(props.get("audioMessageId") or ""),
                "actions": actions,
                "imported": imported,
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
            strategy = _queue_strategy(props.get("strategy"))
            name = _safe_name(props.get("name") or f"Очередь {nid}", 90)
            members = []
            raw_members = props.get("members") if isinstance(props.get("members"), list) else []
            for index, member in enumerate(raw_members, 1):
                if isinstance(member, dict):
                    member_ext = str(member.get("extension") or "").strip()
                    try:
                        member_priority = int(member.get("priority") or index)
                    except Exception:
                        member_priority = index
                else:
                    member_ext, member_priority = str(member or "").strip(), index
                if member_ext:
                    members.append({"extension": member_ext, "priority": member_priority})
            if not members:
                warn(f"queue-members-{nid}", f"Очередь «{name}» создаётся без участников: назначьте операторов в MikoPBX после импорта.")
            seconds_value = props.get("secondsToRing")
            try:
                seconds_to_ring = int(seconds_value if seconds_value not in (None, "") else 15)
            except Exception:
                seconds_to_ring = 15
            seconds_to_ring = max(1, min(7200, seconds_to_ring))
            # Импортированная очередь хранит все три failover-поля MikoPBX.
            # Один выход «out» в схеме показывает основной путь; если его
            # переподключили, новый адрес применяется ко всем трём полям.
            failover = props.get("failover") if isinstance(props.get("failover"), dict) else None
            if failover:
                original_primary = str(failover.get("primary") or "").strip()
                if te == original_primary:
                    timeout_ext_plan = str(failover.get("timeout") or "").strip() or te
                    redirect_unanswered = str(failover.get("unanswered") or "").strip()
                    redirect_empty = str(failover.get("empty") or "").strip()
                else:
                    timeout_ext_plan, redirect_unanswered, redirect_empty = te, te, te
            else:
                timeout_ext_plan, redirect_unanswered, redirect_empty = te, te, te
            source_description = str(props.get("sourceDescription") or "").strip()
            source_id = str(props.get("sourceId") or "").strip()
            imported = bool(source_id or props.get("sourceExtension"))
            if imported:
                description = source_description[:500]
            else:
                description = (f"{prefix} {source_description}" if source_description else f"{prefix} {nid}")[:500]
            resource_id = source_id if source_id and source_id not in claimed_source_ids else _plan_uniqid("QUEUE", config_id, nid)
            if source_id:
                claimed_source_ids.add(source_id)
            resource = {
                "id": resource_id,
                "name": name,
                "extension": ext,
                "strategy": strategy,
                "seconds_to_ring_each_member": str(seconds_to_ring),
                "timeout_to_redirect_to_extension": timeout,
                "timeout_extension": timeout_ext_plan,
                "redirect_to_extension_if_unanswered": redirect_unanswered,
                "redirect_to_extension_if_empty": redirect_empty,
                "members": members,
                "description": description,
                "imported": imported,
            }
            extra_settings = props.get("sourceSettings") if isinstance(props.get("sourceSettings"), dict) else {}
            for key in QUEUE_EXTRA_FIELDS:
                if key in extra_settings:
                    resource[key] = extra_settings[key]
            queue_resources.append(resource)

    # Входящие маршруты из условия «DID = ...» сразу после start.
    incoming_routes = []
    outwork_resources = []
    converted_conditions: set[str] = set()
    start = next((n for n in nodes if n.get("type") == "start"), None)
    entry_extension = None
    if start:
        first = first_edge(start["id"], "out")
        if first:
            target_node = node_by_id.get(first.get("to")) or {}
            # Сначала проходим цепочку глобальных условий нерабочего времени.
            while (target_node.get("type") == "condition"
                   and (target_node.get("props") or {}).get("conditionKind") == "outwork"):
                cond_props = target_node.get("props") or {}
                yes_edge = first_edge(target_node["id"], "yes")
                no_edge = first_edge(target_node["id"], "no")
                action_ext = target_ext(yes_edge.get("to")) if yes_edge else None
                rules = cond_props.get("outworkRules") if isinstance(cond_props.get("outworkRules"), list) else []
                for index, rule in enumerate(rules, 1):
                    if not isinstance(rule, dict):
                        continue
                    if str(rule.get("action") or "extension").lower() != "extension" or not action_ext:
                        continue
                    description = str(rule.get("description") or rule.get("name") or "Нерабочее время")[:500]
                    outwork_resources.append({
                        "id": str(rule.get("id") or "").strip(),
                        "name": description,
                        "description": description,
                        "calType": str(rule.get("calType") or "timeframe"),
                        "date_from": str(rule.get("date_from") or ""),
                        "date_to": str(rule.get("date_to") or ""),
                        "weekday_from": str(rule.get("weekday_from") if rule.get("weekday_from") not in (None, "") else "-1"),
                        "weekday_to": str(rule.get("weekday_to") if rule.get("weekday_to") not in (None, "") else "-1"),
                        "time_from": str(rule.get("time_from") or "00:00"),
                        "time_to": str(rule.get("time_to") or "23:59"),
                        "priority": int(rule.get("priority") or index),
                        "allowRestriction": False,
                        "action": "extension",
                        "extension": action_ext,
                        "audio_message_id": str(rule.get("audio_message_id") or ""),
                        "calUrl": str(rule.get("calUrl") or ""),
                        "calUser": str(rule.get("calUser") or ""),
                        "calSecret": str(rule.get("calSecret") or ""),
                    })
                converted_conditions.add(target_node["id"])
                target_node = (node_by_id.get(no_edge.get("to")) or {}) if no_edge else {}
            if not target_node:
                entry_extension = None
            elif target_node.get("type") == "condition":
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
                entry_extension = target_ext(target_node.get("id"))
                if not entry_extension:
                    warn("start-entry", "От входящего звонка нет перехода к поддерживаемому блоку MikoPBX.")

    # Входящие маршруты, импортированные из MikoPBX: catch-all, DID и резервные.
    # Они не всегда выражаются блоками схемы, но должны переживать обратное применение.
    if start:
        source_routes = (start.get("props") or {}).get("sourceRoutes")
        if isinstance(source_routes, list):
            seen_route_ids = {str(r.get("id")) for r in incoming_routes if r.get("id")}
            seen_route_keys = {(str(r.get("number") or ""), str(r.get("extension") or "")) for r in incoming_routes}
            for index, route in enumerate(source_routes, 1):
                if not isinstance(route, dict):
                    continue
                route_ext = str(route.get("extension") or "").strip()
                if not route_ext:
                    continue
                route_id = str(route.get("id") or "").strip()
                route_key = (str(route.get("number") or ""), route_ext)
                if (route_id and route_id in seen_route_ids) or route_key in seen_route_keys:
                    continue
                try:
                    route_priority = int(route.get("priority") or index)
                except Exception:
                    route_priority = index
                try:
                    route_timeout = int(route.get("timeout") or 120)
                except Exception:
                    route_timeout = 120
                incoming_routes.append({
                    "id": route_id,
                    "rulename": str(route.get("rulename") or "")[:100],
                    "number": str(route.get("number") or ""),
                    "providerid": str(route.get("providerid") if route.get("providerid") is not None else (route.get("provider") or "")),
                    "priority": route_priority,
                    "timeout": route_timeout,
                    "extension": route_ext,
                    "action": str(route.get("action") or ""),
                    "note": str(route.get("note") or "")[:1024],
                    "audio_message_id": str(route.get("audio_message_id") or ""),
                    "imported": True,
                })
                seen_route_ids.add(route_id)
                seen_route_keys.add(route_key)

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
    all_targets = ([r["timeout_extension"] for r in queue_resources] + all_actions
                   + [r["extension"] for r in incoming_routes] + [r["extension"] for r in outwork_resources])
    references = sorted({x for x in all_targets if x and x not in ("hangup",) and not any(x == r["extension"] for r in ivr_resources + queue_resources)})
    return {
        "format": "mikopbx-plan/1", "generated_at": _now(),
        "source": {"app": "MIKOcfg", "version": __version__, "config_id": config_id, "config_name": config_name},
        "entry_extension": entry_extension,
        "resources": {"ivr_menus": ivr_resources, "call_queues": queue_resources,
                      "incoming_routes": incoming_routes, "outwork_times": outwork_resources},
        "references": {"extensions": references, "system_extensions": ["hangup"]},
        "warnings": warnings,
        "stats": {"ivr_menus": len(ivr_resources), "call_queues": len(queue_resources),
                  "incoming_routes": len(incoming_routes), "outwork_times": len(outwork_resources),
                  "warnings": len(warnings)},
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
    stats = {"ivr_menus": 0, "call_queues": 0, "incoming_routes": 0, "outwork_times": 0, "actions": 0}
    ivr_columns = {r[1] for r in con.execute('PRAGMA table_info("m_IvrMenu")')}
    queue_columns = {r[1] for r in con.execute('PRAGMA table_info("m_CallQueues")')}
    route_columns = {r[1] for r in con.execute('PRAGMA table_info("m_IncomingRoutingTable")')}

    def ensure_extension(number: str, ext_type: str, callerid: str):
        if con.execute("SELECT 1 FROM m_Extensions WHERE number = ?", (number,)).fetchone():
            con.execute("UPDATE m_Extensions SET callerid = ?, type = ? WHERE number = ?", (callerid[:100], ext_type, number))
        else:
            con.execute(
                "INSERT INTO m_Extensions(number, type, callerid, userid, show_in_phonebook, public_access, is_general_user_number) VALUES(?,?,?,?,?,?,?)",
                (number, ext_type, callerid[:100], None, "1", "1", "0"),
            )

    def queue_value(key: str, value):
        if key in ("announce_position", "announce_hold_time"):
            return 1 if value in (True, 1, "1", "true", "True") else 0
        if key in ("seconds_for_wrapup", "number_unanswered_calls_to_redirect", "number_repeat_unanswered_to_redirect"):
            try:
                return int(value or 0)
            except Exception:
                return 0
        if key == "recive_calls_while_on_a_call":
            return "1" if str(value).strip().lower() in ("1", "true", "yes", "on") else "0"
        if key == "periodic_announce_frequency":
            try:
                return int(value) if value not in (None, "") else None
            except Exception:
                return None
        return "" if value is None else str(value)

    for ivr in resources.get("ivr_menus", []):
        ext = str(ivr.get("extension") or "")
        if not ext:
            continue
        imported = bool(ivr.get("imported"))
        existing = None
        if imported:
            if ivr.get("id"):
                existing = con.execute("SELECT uniqid, extension FROM m_IvrMenu WHERE uniqid = ?", (str(ivr["id"]),)).fetchone()
            if not existing:
                existing = con.execute("SELECT uniqid, extension FROM m_IvrMenu WHERE extension = ?", (ext,)).fetchone()
        data = {
            "uniqid": ivr["id"],
            "extension": ext,
            "audio_message_id": ivr.get("audio_message_id") or "",
            "name": ivr.get("name", "")[:255],
            "timeout": int(ivr.get("timeout") or 7),
            "timeout_extension": ivr.get("timeout_extension") or "hangup",
            "allow_enter_any_internal_extension": "1" if _truthy(ivr.get("allow_enter_any_internal_extension")) else "0",
            "number_of_repeat": int(ivr.get("number_of_repeat") or 3),
            "description": ivr.get("description", "")[:500],
        }
        data = {k: v for k, v in data.items() if k in ivr_columns}
        if existing:
            uniqid = existing["uniqid"]
            old_ext = str(existing["extension"] or "")
            if old_ext != ext and con.execute("SELECT 1 FROM m_Extensions WHERE number = ?", (ext,)).fetchone():
                continue
            if old_ext != ext:
                con.execute("DELETE FROM m_Extensions WHERE number = ? AND type = 'IVR MENU'", (old_ext,))
            ensure_extension(ext, "IVR MENU", ivr.get("name", ""))
            con.execute("DELETE FROM m_IvrMenuActions WHERE ivr_menu_id = ?", (uniqid,))
            update_data = {k: v for k, v in data.items() if k != "uniqid"}
            if update_data:
                assignments = ", ".join(f'"{k}" = ?' for k in update_data)
                con.execute(f"UPDATE m_IvrMenu SET {assignments} WHERE uniqid = ?", (*update_data.values(), uniqid))
            action_menu_id = uniqid
        else:
            if con.execute("SELECT 1 FROM m_Extensions WHERE number = ?", (ext,)).fetchone():
                continue
            ensure_extension(ext, "IVR MENU", ivr.get("name", ""))
            columns = list(data.keys())
            con.execute(
                f"INSERT INTO m_IvrMenu({', '.join(chr(34) + k + chr(34) for k in columns)}) VALUES({', '.join('?' for _ in columns)})",
                tuple(data[k] for k in columns),
            )
            action_menu_id = ivr["id"]
        for action in ivr.get("actions", []):
            con.execute("INSERT INTO m_IvrMenuActions(ivr_menu_id, digits, extension) VALUES(?,?,?)",
                        (action_menu_id, str(action["digits"]), str(action["extension"])))
            stats["actions"] += 1
        stats["ivr_menus"] += 1

    for q in resources.get("call_queues", []):
        ext = str(q.get("extension") or "")
        if not ext:
            continue
        imported = bool(q.get("imported"))
        existing = None
        if imported:
            if q.get("id"):
                existing = con.execute("SELECT uniqid, extension FROM m_CallQueues WHERE uniqid = ?", (str(q["id"]),)).fetchone()
            if not existing:
                existing = con.execute("SELECT uniqid, extension FROM m_CallQueues WHERE extension = ?", (ext,)).fetchone()
        data = {
            "uniqid": q["id"],
            "name": q.get("name", "")[:100],
            "extension": ext,
            "strategy": _queue_strategy(q.get("strategy")),
            "seconds_to_ring_each_member": str(q.get("seconds_to_ring_each_member") or "15"),
            "seconds_for_wrapup": queue_value("seconds_for_wrapup", q.get("seconds_for_wrapup")),
            "recive_calls_while_on_a_call": queue_value("recive_calls_while_on_a_call", q.get("recive_calls_while_on_a_call")),
            "caller_hear": str(q.get("caller_hear") or "ringing"),
            "announce_position": queue_value("announce_position", q.get("announce_position")),
            "announce_hold_time": queue_value("announce_hold_time", q.get("announce_hold_time")),
            "timeout_to_redirect_to_extension": int(q.get("timeout_to_redirect_to_extension") or 45),
            "timeout_extension": q.get("timeout_extension") or "hangup",
            "redirect_to_extension_if_unanswered": str(q.get("redirect_to_extension_if_unanswered") or ""),
            "redirect_to_extension_if_empty": str(q.get("redirect_to_extension_if_empty") or ""),
            "description": q.get("description", "")[:500],
        }
        for key in QUEUE_EXTRA_FIELDS:
            if key in q:
                data[key] = queue_value(key, q.get(key))
            elif not existing:
                data[key] = queue_value(key, None)
        data = {k: v for k, v in data.items() if k in queue_columns}
        if existing:
            uniqid = existing["uniqid"]
            old_ext = str(existing["extension"] or "")
            if old_ext != ext and con.execute("SELECT 1 FROM m_Extensions WHERE number = ?", (ext,)).fetchone():
                continue
            if old_ext != ext:
                con.execute("DELETE FROM m_Extensions WHERE number = ? AND type = 'QUEUE'", (old_ext,))
            ensure_extension(ext, "QUEUE", q.get("name", ""))
            con.execute("DELETE FROM m_CallQueueMembers WHERE queue = ?", (uniqid,))
            update_data = {k: v for k, v in data.items() if k != "uniqid"}
            if update_data:
                assignments = ", ".join(f'"{k}" = ?' for k in update_data)
                con.execute(f"UPDATE m_CallQueues SET {assignments} WHERE uniqid = ?", (*update_data.values(), uniqid))
            member_queue_id = uniqid
        else:
            if con.execute("SELECT 1 FROM m_Extensions WHERE number = ?", (ext,)).fetchone():
                continue
            ensure_extension(ext, "QUEUE", q.get("name", ""))
            columns = list(data.keys())
            con.execute(
                f"INSERT INTO m_CallQueues({', '.join(chr(34) + k + chr(34) for k in columns)}) VALUES({', '.join('?' for _ in columns)})",
                tuple(data[k] for k in columns),
            )
            member_queue_id = q["id"]
        for member in q.get("members", []):
            if isinstance(member, dict) and member.get("extension"):
                con.execute("INSERT INTO m_CallQueueMembers(queue, extension, priority) VALUES(?,?,?)",
                            (member_queue_id, str(member["extension"]), int(member.get("priority") or 0)))
        stats["call_queues"] += 1

    for route in resources.get("incoming_routes", []):
        imported = bool(route.get("imported"))
        existing = None
        if imported:
            if route.get("id"):
                existing = con.execute("SELECT id FROM m_IncomingRoutingTable WHERE id = ?", (str(route["id"]),)).fetchone()
            if not existing:
                existing = con.execute(
                    "SELECT id FROM m_IncomingRoutingTable WHERE number = ? AND extension = ? AND COALESCE(provider, 'none') = ?",
                    (str(route.get("number") or ""), str(route.get("extension") or ""), str(route.get("providerid") or "none")),
                ).fetchone()
        data = {
            "rulename": route.get("rulename", "")[:100],
            "number": str(route.get("number") or ""),
            "extension": str(route.get("extension") or ""),
            "provider": route.get("providerid") if route.get("providerid") is not None else "none",
            "priority": int(route.get("priority") or 1),
            "timeout": int(route.get("timeout") or 120),
            "action": route.get("action") or "",
            "note": route.get("note", "")[:1024],
            "audio_message_id": route.get("audio_message_id") or None,
        }
        data = {k: v for k, v in data.items() if k in route_columns}
        if existing:
            update_data = {k: v for k, v in data.items() if k != "id"}
            assignments = ", ".join(f'"{k}" = ?' for k in update_data)
            con.execute(f"UPDATE m_IncomingRoutingTable SET {assignments} WHERE id = ?", (*update_data.values(), existing["id"]))
        else:
            columns = list(data.keys())
            con.execute(
                f"INSERT INTO m_IncomingRoutingTable({', '.join(chr(34) + k + chr(34) for k in columns)}) VALUES({', '.join('?' for _ in columns)})",
                tuple(data[k] for k in columns),
            )
        stats["incoming_routes"] += 1
    table_names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "m_OutWorkTimes" in table_names:
        for rule in resources.get("outwork_times", []):
            try:
                rule_id = int(str(rule.get("id") or "")) if str(rule.get("id") or "").isdigit() else None
            except Exception:
                rule_id = None
            existing = con.execute("SELECT id FROM m_OutWorkTimes WHERE id=?", (rule_id,)).fetchone() if rule_id else None
            weekday_from = int(rule.get("weekday_from") or -1) if str(rule.get("weekday_from") or "-1").lstrip("-").isdigit() else -1
            weekday_to = int(rule.get("weekday_to") or -1) if str(rule.get("weekday_to") or "-1").lstrip("-").isdigit() else -1
            audio_id = int(rule.get("audio_message_id") or 0) if str(rule.get("audio_message_id") or "0").isdigit() else None
            values = (
                str(rule.get("date_from") or ""), str(rule.get("date_to") or ""), weekday_from, weekday_to,
                str(rule.get("time_from") or "00:00"), str(rule.get("time_to") or "23:59"),
                str(rule.get("action") or "extension"), str(rule.get("extension") or ""), audio_id,
                str(rule.get("description") or rule.get("name") or "Нерабочее время")[:500],
                "1" if _truthy(rule.get("allowRestriction")) else "0", int(rule.get("priority") or 0),
                str(rule.get("calType") or "timeframe"),
                str(rule.get("calUrl") or ""), str(rule.get("calUser") or ""), str(rule.get("calSecret") or ""),
            )
            if existing:
                con.execute(
                    "UPDATE m_OutWorkTimes SET date_from=?, date_to=?, weekday_from=?, weekday_to=?, time_from=?, time_to=?, "
                    "action=?, extension=?, audio_message_id=?, description=?, allowRestriction=?, priority=?, calType=?, "
                    "calUrl=?, calUser=?, calSecret=? WHERE id=?",
                    (*values, rule_id),
                )
            elif rule_id:
                con.execute(
                    "INSERT INTO m_OutWorkTimes(id, date_from, date_to, weekday_from, weekday_to, time_from, time_to, "
                    "action, extension, audio_message_id, description, allowRestriction, priority, calType, calUrl, calUser, calSecret) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (rule_id, *values),
                )
            else:
                con.execute(
                    "INSERT INTO m_OutWorkTimes(date_from, date_to, weekday_from, weekday_to, time_from, time_to, "
                    "action, extension, audio_message_id, description, allowRestriction, priority, calType, calUrl, calUser, calSecret) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    values,
                )
            stats["outwork_times"] += 1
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
        if by_rule:
            if resource.get("id") and str(item.get("id")) == str(resource.get("id")):
                return item
            if str(item.get("number")) == str(resource.get("number")):
                if (str(item.get("extension")) == str(resource.get("extension"))
                        and str(item.get("providerid") or item.get("provider") or "none")
                        == str(resource.get("providerid") or "none")):
                    return item
                if (str(item.get("rulename")) == str(resource.get("rulename"))
                        or str(item.get("note")) == str(resource.get("note"))):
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
    try:
        existing_outwork = client.list_outwork_times()
    except MikoPBXError:
        existing_outwork = []

    def apply(kind, resource, existing, create, update, route=False, match=None):
        try:
            found = match(existing, resource) if match else _find_existing(existing, resource, by_rule=route)
            payload = {k: v for k, v in resource.items() if k != "imported"}
            if found:
                rid = found.get("id")
                update(rid, payload)
                result["updated"] += 1
                result["items"].append({"kind": kind, "action": "updated", "id": str(rid)})
            else:
                if not payload.get("id"):
                    payload.pop("id", None)
                res = create(payload)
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
    def match_outwork(items, resource):
        for item in items:
            if not isinstance(item, dict):
                continue
            if resource.get("id") and str(item.get("id")) == str(resource.get("id")):
                return item
            if str(item.get("description") or item.get("name") or "") == str(resource.get("description") or ""):
                return item
        return None
    for r in resources.get("outwork_times", []):
        apply("outwork_time", r, existing_outwork, client.create_outwork_time, client.update_outwork_time, match=match_outwork)
    return result


def _graph_from_mikopbx_data(ivrs, queues, routes, exts, outwork=None) -> tuple[dict, dict]:
    """Строит редактируемую схему MIKOcfg из IVR, очередей, маршрутов,
    номеров и глобальных правил «Нерабочее время»."""
    ivrs, queues, routes, exts, outwork = (
        list(ivrs or []), list(queues or []), list(routes or []), list(exts or []), list(outwork or [])
    )
    nodes, edges = [], []
    node_by_ext: dict[str, dict] = {}
    used_keys = set()

    def as_int(value, default):
        try:
            return int(value)
        except Exception:
            return default

    def clean_text(value, limit=200):
        text = re.sub(r"<[^>]+>", " ", str(value or ""))
        return re.sub(r"\s+", " ", text).strip()[:limit]

    def weekday_number(value):
        names = {"понедельник": "1", "вторник": "2", "среда": "3", "четверг": "4", "пятница": "5", "суббота": "6", "воскресенье": "7"}
        text = str(value or "").strip().lower()
        if text in names:
            return names[text]
        try:
            return str(int(float(text)))
        except Exception:
            return str(value or "")

    def add_node(ntype, props, col, row, preferred_id=None):
        nid = preferred_id or f"n{len(nodes) + 1}"
        base, k = nid, 2
        while nid in used_keys:
            nid = f"{base}_{k}"; k += 1
        used_keys.add(nid)
        n = {"id": nid, "type": ntype, "x": 20 + col * 330, "y": 30 + row * 190, "props": props}
        nodes.append(n)
        return n

    start = add_node("start", {}, 0, 0, "n_start")
    for q in queues:
        if not isinstance(q, dict) or not q.get("extension"):
            continue
        timeout = as_int(q.get("timeout_to_redirect_to_extension") or q.get("seconds_to_ring_each_member"), 45)
        members = []
        for m in q.get("members") if isinstance(q.get("members"), list) else []:
            if isinstance(m, dict):
                ext = str(m.get("extension") or "").strip()
            else:
                ext = str(m or "").strip()
            if ext:
                members.append(ext)
        raw_strategy = str(q.get("strategy") or "ringall").lower()
        strategy = raw_strategy if raw_strategy in QUEUE_STRATEGIES else "ringall"
        queue_settings = {key: q.get(key) for key in QUEUE_EXTRA_FIELDS if key in q}
        queue_failover = {
            "timeout": str(q.get("timeout_extension") or ""),
            "empty": str(q.get("redirect_to_extension_if_empty") or ""),
            "unanswered": str(q.get("redirect_to_extension_if_unanswered") or ""),
            "primary": str(q.get("redirect_to_extension_if_unanswered") or q.get("timeout_extension")
                           or q.get("redirect_to_extension_if_empty") or ""),
        }
        n = add_node("queue", {
            "name": str(q.get("name") or "Очередь")[:60],
            "timeout": timeout,
            "strategy": strategy,
            "members": members,
            "secondsToRing": as_int(q.get("seconds_to_ring_each_member"), 15),
            "sourceExtension": str(q["extension"]),
            "sourceId": str(q.get("id") or ""),
            "sourceDescription": str(q.get("description") or ""),
            "failover": queue_failover,
            "sourceSettings": queue_settings,
        }, 1, len(node_by_ext) % 6)
        node_by_ext[str(q["extension"])] = n

    for ivr in ivrs:
        if not isinstance(ivr, dict) or not ivr.get("extension"):
            continue
        raw_actions = ivr.get("actions") if isinstance(ivr.get("actions"), list) else []
        items = []
        for a in raw_actions:
            if isinstance(a, dict) and a.get("digits") is not None:
                items.append({"key": str(a.get("digits")), "label": str(a.get("extension") or "Действие")[:60]})
            elif isinstance(a, dict) and a.get("digits") is None:
                items.append({"key": "", "label": clean_text(a.get("represent") or "Действие", 60)})
        timeout_ext = str(ivr.get("timeout_extension") or "")
        if not items and not timeout_ext:
            timeout_ext = "hangup"
        n = add_node("ivr", {
            "items": items,
            "timeout": as_int(ivr.get("timeout"), 7),
            "numberOfRepeat": as_int(ivr.get("number_of_repeat"), 3),
            "audioMessageId": str(ivr.get("audio_message_id") or ""),
            "timeoutExtension": timeout_ext,
            "allowEnterAny": _truthy(ivr.get("allow_enter_any_internal_extension")),
            "sourceExtension": str(ivr["extension"]),
            "sourceId": str(ivr.get("id") or ""),
            "sourceName": str(ivr.get("name") or ""),
            "sourceDescription": str(ivr.get("description") or ""),
        }, 1, len(node_by_ext) % 6 + 2)
        node_by_ext[str(ivr["extension"])] = n

    def ensure_target(ext_number: str | None):
        if not ext_number:
            return None
        e = str(ext_number)
        if e in node_by_ext:
            return node_by_ext[e]
        if e in ("hangup", "busy", "did2user"):
            n = add_node("hangup", {}, 3, len(used_keys) % 5)
            node_by_ext[e] = n
            return n
        if e == "voicemail":
            n = add_node("extension", {"number": "voicemail", "fullName": "Голосовая почта", "sourceExtension": "voicemail"}, 2, len(used_keys) % 6)
            node_by_ext[e] = n
            h = add_node("hangup", {}, 3, len(used_keys) % 5)
            edges.append({"id": f"e{len(edges)+1}", "from": n["id"], "fromPort": "out", "to": h["id"], "toPort": "in"})
            return n
        ext_info = next((x for x in exts if isinstance(x, dict) and str(x.get("number")) == e), {})
        name = clean_text(ext_info.get("callerid") or ext_info.get("name") or ext_info.get("represent") or "Из MikoPBX", 80) or "Из MikoPBX"
        n = add_node("extension", {"number": e, "fullName": name}, 2, len(used_keys) % 6)
        node_by_ext[e] = n
        return n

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
            if digits and target:
                edges.append({"id": f"e{len(edges)+1}", "from": src["id"], "fromPort": digits, "to": target["id"], "toPort": "in"})
        timeout_target = ensure_target(str(ivr.get("timeout_extension") or "") or None)
        if timeout_target:
            edges.append({"id": f"e{len(edges)+1}", "from": src["id"], "fromPort": "timeout", "to": timeout_target["id"], "toPort": "in"})

    for q in queues:
        if not isinstance(q, dict) or not q.get("extension"):
            continue
        src = node_by_ext.get(str(q["extension"]))
        target_ext = q.get("redirect_to_extension_if_unanswered") or q.get("timeout_extension") or q.get("redirect_to_extension_if_empty")
        target = ensure_target(target_ext) if target_ext else ensure_target("hangup")
        if src and target:
            edges.append({"id": f"e{len(edges)+1}", "from": src["id"], "fromPort": "out", "to": target["id"], "toPort": "in"})

    # Основной вход — первый активный входящий маршрут, иначе первый IVR/очередь.
    real_routes = [r for r in routes if isinstance(r, dict) and r.get("extension") and str(r.get("action") or "") != "busy"]
    real_routes.sort(key=lambda r: int(r.get("priority") or 0))
    entry_ext = str(real_routes[0].get("extension")) if real_routes else ""
    start["props"]["sourceRoutes"] = [{
        "id": str(r.get("id") or ""),
        "rulename": str(r.get("rulename") or "")[:100],
        "number": str(r.get("number") or ""),
        "extension": str(r.get("extension") or ""),
        "providerid": str(r.get("providerid") if r.get("providerid") is not None else (r.get("provider") or "")),
        "priority": as_int(r.get("priority"), 1),
        "timeout": as_int(r.get("timeout"), 120),
        "action": str(r.get("action") or ""),
        "note": str(r.get("note") or "")[:1024],
        "audio_message_id": str(r.get("audio_message_id") or ""),
    } for r in real_routes]
    main_target = ensure_target(entry_ext) if entry_ext else None
    if not main_target:
        main_target = next((n for n in nodes if n["type"] in ("ivr", "queue")), None)
    if not main_target:
        main_target = ensure_target("hangup")

    # Глобальные правила нерабочего времени: условие с ветками «да» (действие правила)
    # и «нет» (обычный маршрут).
    groups: dict[str, list[dict]] = {}
    for rule in outwork:
        if not isinstance(rule, dict):
            continue
        if str(rule.get("action") or "extension").lower() != "extension":
            continue
        ext = str(rule.get("extension") or "").strip()
        if not ext or _truthy(rule.get("allowRestriction")):
            continue
        groups.setdefault(ext, []).append(rule)
    order = sorted(groups, key=lambda ext: min(as_int(r.get("priority"), 9999) for r in groups[ext]))
    conditions: list[tuple[dict, dict]] = []
    for ext in order:
        rules = sorted(groups[ext], key=lambda r: as_int(r.get("priority"), 9999))
        target = ensure_target(ext)
        if not target:
            continue
        normalized = []
        for rule in rules:
            description = clean_text(rule.get("description") or rule.get("name") or "Нерабочее время", 160)
            normalized.append({
                "id": str(rule.get("id") or ""),
                "description": description,
                "calType": str(rule.get("calType") or "timeframe"),
                "date_from": str(rule.get("date_from") or ""),
                "date_to": str(rule.get("date_to") or ""),
                "weekday_from": weekday_number(rule.get("weekday_from")),
                "weekday_to": weekday_number(rule.get("weekday_to")),
                "time_from": str(rule.get("time_from") or "00:00"),
                "time_to": str(rule.get("time_to") or "23:59"),
                "priority": as_int(rule.get("priority"), len(normalized) + 1),
                "allowRestriction": False,
                "action": "extension",
                "extension": ext,
                "audio_message_id": str(rule.get("audio_message_id") or ""),
                "calUrl": str(rule.get("calUrl") or ""),
                "calUser": str(rule.get("calUser") or ""),
                "calSecret": str(rule.get("calSecret") or ""),
            })
        summary = "; ".join(item["description"] for item in normalized if item["description"]) or "Нерабочее время"
        cond = add_node("condition", {"condition": summary[:240], "conditionKind": "outwork", "outworkRules": normalized}, 0, len(conditions) + 1)
        conditions.append((cond, target))

    if conditions:
        edges.append({"id": f"e{len(edges)+1}", "from": start["id"], "fromPort": "out", "to": conditions[0][0]["id"], "toPort": "in"})
        for index, (cond, target) in enumerate(conditions):
            edges.append({"id": f"e{len(edges)+1}", "from": cond["id"], "fromPort": "yes", "to": target["id"], "toPort": "in"})
            next_target = conditions[index + 1][0] if index + 1 < len(conditions) else main_target
            if next_target:
                edges.append({"id": f"e{len(edges)+1}", "from": cond["id"], "fromPort": "no", "to": next_target["id"], "toPort": "in"})
    elif main_target:
        edges.insert(0, {"id": f"e{len(edges)+1}", "from": start["id"], "fromPort": "out", "to": main_target["id"], "toPort": "in"})

    seen_ports, clean_edges = set(), []
    for e in edges:
        key = (e["from"], e["fromPort"])
        if key in seen_ports:
            continue
        seen_ports.add(key)
        e["id"] = f"e{len(clean_edges)+1}"
        clean_edges.append(e)
    _layout_pulled_graph(nodes, clean_edges)
    info = {
        "ivr_menus": len(ivrs), "call_queues": len(queues), "incoming_routes": len(routes),
        "extensions": len(exts), "outwork_times": len(outwork), "outwork_groups": len(conditions),
        "entry_extension": entry_ext, "nodes": len(nodes), "edges": len(clean_edges),
    }
    return {"version": 1, "nodes": nodes, "edges": clean_edges}, info


def pull_graph_from_mikopbx(client: MikoPBXClient) -> tuple[dict, dict]:
    """Строит редактируемую схему MIKOcfg по текущим IVR, очередям и маршрутам MikoPBX."""
    ivrs = []
    for item in client.list_ivr_menus():
        if isinstance(item, dict):
            detail = client.get_ivr_menu(item.get("id")) if item.get("id") else {}
            ivrs.append({**item, **detail})
    queues = []
    for item in client.list_call_queues():
        if isinstance(item, dict):
            detail = client.get_call_queue(item.get("id")) if item.get("id") else {}
            queues.append({**item, **detail})
    routes = []
    for item in client.list_incoming_routes():
        if isinstance(item, dict):
            detail = client.get_incoming_route(item.get("id")) if item.get("id") else {}
            routes.append({**item, **detail})
    try:
        exts = client.list_extensions()
    except MikoPBXError:
        exts = []
    outwork = []
    try:
        for item in client.list_outwork_times():
            if isinstance(item, dict):
                detail = client.get_outwork_time(item.get("id")) if item.get("id") else {}
                outwork.append({**item, **detail})
    except MikoPBXError:
        outwork = []
    return _graph_from_mikopbx_data(ivrs, queues, routes, exts, outwork)


def pull_graph_from_baseline(sql_text: str) -> tuple[dict, dict]:
    """Строит редактируемую схему из сохранённого SQL-дампа MikoPBX."""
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

        exts = [dict(r) for r in con.execute("SELECT number, callerid, type FROM m_Extensions")]
        actions: dict[str, list[dict]] = {}
        for r in con.execute("SELECT ivr_menu_id, digits, extension FROM m_IvrMenuActions ORDER BY id"):
            row = dict(r)
            actions.setdefault(str(row.get("ivr_menu_id") or ""), []).append(
                {"digits": row.get("digits"), "extension": row.get("extension")}
            )
        ivrs = []
        for r in con.execute("SELECT * FROM m_IvrMenu ORDER BY id"):
            row = dict(r)
            uid = str(row.get("uniqid") or row.get("id") or "")
            numeric_id = str(row.get("id") or "")
            row.update({
                "id": uid,
                "description": row.get("description") or "",
                "actions": actions.get(uid) or actions.get(numeric_id) or [],
            })
            ivrs.append(row)
        queue_members: dict[str, list[dict]] = {}
        for r in con.execute("SELECT queue, extension, priority FROM m_CallQueueMembers ORDER BY priority, id"):
            row = dict(r)
            queue_members.setdefault(str(row.get("queue") or ""), []).append(
                {"extension": str(row.get("extension") or ""), "priority": row.get("priority")}
            )
        queues = []
        for r in con.execute("SELECT * FROM m_CallQueues ORDER BY id"):
            row = dict(r)
            uid = str(row.get("uniqid") or row.get("id") or "")
            row.update({
                "id": uid,
                "description": row.get("description") or "",
                "members": queue_members.get(uid, []),
            })
            queues.append(row)
        routes = [dict(r) for r in con.execute("SELECT * FROM m_IncomingRoutingTable ORDER BY id")]
        outwork = []
        if "m_OutWorkTimes" in tables:
            outwork = [dict(r) for r in con.execute("SELECT * FROM m_OutWorkTimes ORDER BY priority, id")]
        return _graph_from_mikopbx_data(ivrs, queues, routes, exts, outwork)
    finally:
        con.close()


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
