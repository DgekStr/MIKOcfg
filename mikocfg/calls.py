"""Журнал звонков MikoPBX: фильтры, сводка и безопасная подготовка записей для UI.

MikoPBX отдаёт CDR через ``GET /pbxcore/api/v3/cdr``. Верхняя граница периода
``dateTo`` у станции эксклюзивная, поэтому наружу MIKOcfg принимает включительные
даты, а в API станции передаёт следующий день. Записи звонков не отдаются
браузеру напрямую: временные ссылки и внутренние пути удаляются, а аудио
проксируется только через авторизованный ``/api/calls/recording``.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta
from typing import Any

from .mikopbx import MikoPBXClient

DISPOSITIONS = ("ANSWERED", "NOANSWER", "BUSY", "FAILED", "CANCEL")
DISPOSITION_ALIASES = {
    "ANSWER": "ANSWERED",
    "ANSWERED": "ANSWERED",
    "NOANSWER": "NOANSWER",
    "NO ANSWER": "NOANSWER",
    "NO_ANSWER": "NOANSWER",
    "BUSY": "BUSY",
    "FAILED": "FAILED",
    "CANCEL": "CANCEL",
}
SORT_FIELDS = {"id", "start", "linkedid", "src_num", "dst_num", "did", "disposition", "duration", "billsec"}
MAX_LIMIT = 500
DEFAULT_LIMIT = 50
MAX_RANGE_DAYS = 365
SUMMARY_MAX_GROUPS = 2000
SUMMARY_BATCH = 500
FILTER_LIMITS = {"src_num": 64, "dst_num": 64, "did": 64, "search": 255, "linkedid": 160}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REPORT_PERIODS = {
    "day": ("День", 0),
    "week": ("Неделя", 6),
    "month": ("Месяц", 29),
    "year": ("Год", 364),
    "custom": ("Период", None),
}


def _first(query: dict, key: str, default: str = "") -> str:
    value = query.get(key)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    return str(value if value is not None else default).strip()


def _clean_text(value: str, max_length: int, label: str) -> str:
    # Убираем управляющие символы, чтобы фильтр не превращался в мусорный запрос.
    text = "".join(ch for ch in str(value or "") if ch >= " " or ch == "\t").strip()
    if len(text) > max_length:
        raise ValueError(f"Поле «{label}» длиннее {max_length} символов.")
    return text


def parse_flag(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "да"):
        return True
    if text in ("0", "false", "no", "off", "нет", ""):
        return False
    return default


def _parse_date(value: str, label: str) -> date:
    if not DATE_RE.fullmatch(value):
        raise ValueError(f"Поле «{label}» должно быть датой в формате ГГГГ-ММ-ДД.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"Поле «{label}» содержит некорректную дату.")


def apply_report_period(data: dict, today: date | None = None) -> dict:
    """Подставляет даты для периода отчёта.

    day/week/month/year — относительные периоды: сегодня, последние 7, 30 и
    365 календарных дней включительно. Для custom даты обязательны и
    проверяются общим parse_filters.
    """
    if not isinstance(data, dict):
        raise ValueError("Ожидается JSON-объект параметров отчёта.")
    period = _first(data, "period", "custom").lower() or "custom"
    if period not in REPORT_PERIODS:
        raise ValueError("Период отчёта должен быть day, week, month, year или custom.")
    out = dict(data)
    out["period"] = period
    if period == "custom":
        if not (_first(out, "dateFrom") or _first(out, "date_from")) or not (_first(out, "dateTo") or _first(out, "date_to")):
            raise ValueError("Для произвольного периода укажите даты «с» и «по».")
        return out
    today = today or date.today()
    days = REPORT_PERIODS[period][1]
    out["dateFrom"] = (today - timedelta(days=days)).isoformat()
    out["dateTo"] = today.isoformat()
    return out


def parse_filters(query: dict) -> dict:
    """Разбирает query-параметры MIKOcfg в валидированный набор фильтров.

    Даты включительные. Если период не задан, используется последние 30 дней
    включительно (аналогично защите MikoPBX от полного сканирования CDR).
    """
    raw_from = _first(query, "dateFrom") or _first(query, "date_from")
    raw_to = _first(query, "dateTo") or _first(query, "date_to")
    if bool(raw_from) != bool(raw_to):
        raise ValueError("Укажите обе даты периода — «с» и «по».")
    if raw_from:
        date_from = _parse_date(raw_from, "Дата начала")
        date_to = _parse_date(raw_to, "Дата окончания")
    else:
        date_to = date.today()
        date_from = date_to - timedelta(days=29)
    if date_from > date_to:
        raise ValueError("Дата начала периода не может быть позже даты окончания.")
    if (date_to - date_from).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"Период не должен превышать {MAX_RANGE_DAYS} дней.")

    labels = {"src_num": "Откуда", "dst_num": "Куда", "did": "DID", "search": "Поиск", "linkedid": "Связка звонка"}
    cleaned = {key: _clean_text(_first(query, key), FILTER_LIMITS[key], labels[key]) for key in labels}

    raw_disposition = _first(query, "disposition").upper().replace("_", " ").strip()
    disposition = ""
    if raw_disposition:
        disposition = DISPOSITION_ALIASES.get(raw_disposition, "")
        if not disposition:
            raise ValueError("Статус звонка должен быть одним из: ANSWERED, NOANSWER, BUSY, FAILED, CANCEL.")

    try:
        limit = int(_first(query, "limit", str(DEFAULT_LIMIT)) or DEFAULT_LIMIT)
    except ValueError:
        raise ValueError("Параметр limit должен быть целым числом.")
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"Размер страницы должен быть от 1 до {MAX_LIMIT}.")
    try:
        offset = int(_first(query, "offset", "0") or "0")
    except ValueError:
        raise ValueError("Параметр offset должен быть целым числом.")
    if offset < 0:
        raise ValueError("Параметр offset не может быть отрицательным.")

    sort = _first(query, "sort", "start").lower()
    if sort not in SORT_FIELDS:
        sort = "start"
    order = _first(query, "order", "desc").lower()
    if order not in ("asc", "desc"):
        order = "desc"

    return {
        "dateFrom": date_from.isoformat(),
        "dateTo": date_to.isoformat(),
        "src_num": cleaned["src_num"],
        "dst_num": cleaned["dst_num"],
        "did": cleaned["did"],
        "disposition": disposition,
        "search": cleaned["search"],
        "linkedid": cleaned["linkedid"],
        "limit": limit,
        "offset": offset,
        "grouped": parse_flag(query.get("grouped"), True),
        "sort": sort,
        "order": order,
    }


def to_mikopbx_params(filters: dict) -> dict:
    """Преобразует фильтры MIKOcfg в query-параметры MikoPBX CDR API."""
    date_to_exclusive = (date.fromisoformat(filters["dateTo"]) + timedelta(days=1)).isoformat()
    params: dict[str, Any] = {
        "dateFrom": filters["dateFrom"],
        "dateTo": date_to_exclusive,
        "limit": int(filters.get("limit", DEFAULT_LIMIT)),
        "offset": int(filters.get("offset", 0)),
        "sort": filters.get("sort") or "start",
        "order": filters.get("order") or "desc",
        "grouped": "true" if filters.get("grouped", True) else "false",
    }
    for key in ("src_num", "dst_num", "did", "disposition", "search", "linkedid"):
        value = filters.get(key)
        if value:
            params[key] = value
    return params


def _mikopbx_sorted_params(filters: dict, limit: int, offset: int) -> dict:
    params = to_mikopbx_params(filters)
    params.update({"limit": int(limit), "offset": int(offset)})
    return params


def _duration(item: dict, grouped: bool) -> tuple[int, int]:
    if grouped and ("totalDuration" in item or "totalBillsec" in item):
        return int(item.get("totalDuration") or 0), int(item.get("totalBillsec") or 0)
    return int(item.get("duration") or 0), int(item.get("billsec") or 0)


def collect_calls(client: MikoPBXClient, filters: dict, first_page: dict | None = None,
                  total: int | None = None, max_groups: int = SUMMARY_MAX_GROUPS) -> dict:
    """Загружает до ``max_groups`` групп/записей и возвращает общий total."""
    grouped = bool(filters.get("grouped", True))
    items: list[dict] = []
    page = first_page if first_page is not None and int(filters.get("offset", 0)) == 0 else None
    if page is not None:
        items = list(page.get("records") or [])[:max_groups]
        pagination = page.get("pagination") or {}
        if total is None:
            total = int(pagination.get("total") or len(items))
        offset = len(items)
    else:
        offset = 0
        page = None
        if total is None:
            page = client.list_calls(_mikopbx_sorted_params(filters, 1, 0))
            total = int((page.get("pagination") or {}).get("total") or 0)

    while offset < int(total or 0) and len(items) < max_groups:
        limit = min(SUMMARY_BATCH, max_groups - len(items))
        page = client.list_calls(_mikopbx_sorted_params(filters, limit, offset))
        batch = list(page.get("records") or [])
        if not batch:
            break
        items.extend(batch[:max_groups - len(items)])
        offset += len(batch)
        if len(batch) < limit:
            break

    scanned = len(items)
    total = max(int(total or 0), scanned)
    return {"items": items, "total": total, "scanned": scanned,
            "truncated": total > scanned, "grouped": grouped}


def summarize_items(items: list[dict], total: int, grouped: bool = True,
                    max_groups: int = SUMMARY_MAX_GROUPS) -> dict:
    """Считает сводку по уже загруженным звонкам (для API и email-отчёта)."""
    scanned = len(items)
    total = max(int(total or 0), scanned)
    by_disposition: Counter[str] = Counter()
    sources: dict[str, dict] = {}
    total_duration = 0
    total_billsec = 0
    answered = 0
    for item in items:
        disposition = str(item.get("disposition") or "UNKNOWN").strip().upper() or "UNKNOWN"
        by_disposition[disposition] += 1
        if disposition == "ANSWERED":
            answered += 1
        duration, billsec = _duration(item, grouped)
        total_duration += duration
        total_billsec += billsec
        source = str(item.get("src_num") or "").strip() or "—"
        entry = sources.get(source)
        if entry is None:
            entry = {"src_num": source, "src_name": "", "calls": 0, "answered": 0, "billsec": 0}
            sources[source] = entry
        entry["calls"] += 1
        if disposition == "ANSWERED":
            entry["answered"] += 1
        entry["billsec"] += billsec
        if not entry["src_name"] and item.get("src_name"):
            entry["src_name"] = str(item.get("src_name"))[:120]

    top_sources = sorted(sources.values(), key=lambda x: (-x["calls"], -x["billsec"], x["src_num"]))[:5]
    return {
        "total": total,
        "scanned": scanned,
        "grouped": grouped,
        "answered": answered,
        "unanswered": scanned - answered,
        "by_disposition": dict(sorted(by_disposition.items())),
        "total_duration": total_duration,
        "total_billsec": total_billsec,
        "avg_billsec": round(total_billsec / answered) if answered else 0,
        "unique_sources": len(sources),
        "top_sources": top_sources,
        "coverage": {
            "scanned": scanned,
            "total": total,
            "max": max_groups,
            "truncated": total > scanned,
        },
    }


def summarize_calls(client: MikoPBXClient, filters: dict, first_page: dict | None = None,
                    total: int | None = None, max_groups: int = SUMMARY_MAX_GROUPS) -> dict:
    """Загружает отфильтрованный журнал (до лимита) и возвращает сводку."""
    collected = collect_calls(client, filters, first_page=first_page, total=total, max_groups=max_groups)
    return summarize_items(collected["items"], collected["total"], collected["grouped"], max_groups)


def _sanitize_record(record: dict) -> dict:
    out = dict(record)
    has_recording = bool(out.get("playback_url") or out.get("download_url"))
    for key in ("recordingfile", "playback_url", "download_url"):
        out.pop(key, None)
    out["has_recording"] = has_recording
    return out


def sanitize_records(data: dict) -> list[dict]:
    """Удаляет из ответа MikoPBX внутренние пути и временные токены записей.

    Браузер получает только признак ``has_recording``; само аудио доступно через
    авторизованный прокси MIKOcfg, который заново запрашивает ссылку у станции.
    """
    result: list[dict] = []
    for item in (data.get("records") or []):
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("records"), list):
            group = dict(item)
            legs = [_sanitize_record(leg) for leg in item["records"] if isinstance(leg, dict)]
            group["records"] = legs
            group["recording_count"] = sum(1 for leg in legs if leg.get("has_recording"))
            group["has_recording"] = group["recording_count"] > 0
            result.append(group)
        else:
            result.append(_sanitize_record(item))
    return result


def public_filters(filters: dict) -> dict:
    return {key: filters.get(key) for key in (
        "dateFrom", "dateTo", "src_num", "dst_num", "did", "disposition", "search",
        "linkedid", "limit", "offset", "grouped", "sort", "order",
    )}
