"""Формирование email-отчёта MIKOcfg о звонках MikoPBX.

Отчёт строится по уже загруженной выборке CDR: краткая сводка и последние
звонки в теле письма, полный список — в CSV-вложении. Внутренние пути записей и
токены доступа в письмо не попадают.
"""
from __future__ import annotations

import csv
import html
import io
import re
from datetime import date

from . import calls, config

REPORT_TOP_CALLS = 50
REPORT_MAX_GROUPS = calls.SUMMARY_MAX_GROUPS
STATUS_LABELS = {
    "ANSWERED": "Отвечен",
    "NOANSWER": "Не отвечен",
    "NO ANSWER": "Не отвечен",
    "BUSY": "Занято",
    "FAILED": "Ошибка",
    "CANCEL": "Отменён",
}
STATUS_COLORS = {
    "ANSWERED": "#2f7d32",
    "NOANSWER": "#9a6a12",
    "NO ANSWER": "#9a6a12",
    "BUSY": "#9a6a12",
    "FAILED": "#b3261e",
    "CANCEL": "#6b7280",
}


def _status_label(value) -> str:
    raw = str(value or "").strip().upper()
    return STATUS_LABELS.get(raw, str(value or "Неизвестно"))


def _fmt_date(value) -> str:
    try:
        return date.fromisoformat(str(value)).strftime("%d.%m.%Y")
    except Exception:
        return str(value or "—")


def _fmt_call_stamp(value) -> str:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?", str(value or ""))
    if not m:
        return str(value or "—")
    return f"{m.group(3)}.{m.group(2)}.{m.group(1)} {m.group(4)}:{m.group(5)}" + (f":{m.group(6)}" if m.group(6) else "")


def _fmt_duration(seconds) -> str:
    try:
        total = max(0, int(round(float(seconds or 0))))
    except Exception:
        total = 0
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} ч {minutes:02d} мин {secs:02d} с"
    if minutes:
        return f"{minutes} мин {secs:02d} с"
    return f"{secs} с"


def _plural(n, one: str, few: str, many: str) -> str:
    n = abs(int(n or 0)) % 100
    if 11 <= n <= 19:
        return many
    n %= 10
    if n == 1:
        return one
    if 2 <= n <= 4:
        return few
    return many


def _duration_seconds(item: dict) -> tuple[int, int]:
    try:
        return int(item.get("totalDuration") or item.get("duration") or 0), int(item.get("totalBillsec") or item.get("billsec") or 0)
    except Exception:
        return 0, 0


def _filter_lines(filters: dict) -> list[str]:
    lines = [f"Период: {_fmt_date(filters.get('dateFrom'))} — {_fmt_date(filters.get('dateTo'))} (включительно)"]
    labels = (
        ("src_num", "Откуда"),
        ("dst_num", "Куда"),
        ("did", "DID"),
        ("search", "Поиск"),
    )
    for key, label in labels:
        value = str(filters.get(key) or "").strip()
        if value:
            lines.append(f"{label}: {value}")
    if filters.get("disposition"):
        lines.append(f"Статус: {_status_label(filters['disposition'])} ({filters['disposition']})")
    return lines


def _disposition_breakdown(summary: dict) -> str:
    counts = summary.get("by_disposition") or {}
    order = ["NOANSWER", "NO ANSWER", "BUSY", "FAILED", "CANCEL"]
    extra = [key for key in counts if key != "ANSWERED" and key not in order]
    parts = []
    for key in order + extra:
        try:
            count = int(counts.get(key) or 0)
        except Exception:
            count = 0
        if count:
            parts.append(f"{_status_label(key)} {count}")
    return " · ".join(parts)


def _top_sources_lines(summary: dict, limit: int = 5) -> list[str]:
    lines = []
    for index, source in enumerate((summary.get("top_sources") or [])[:limit], 1):
        number = str(source.get("src_num") or "").strip()
        name = str(source.get("src_name") or "").strip()
        title = name or number or "—"
        if number and number != title:
            title += f" ({number})"
        call_count = int(source.get("calls") or 0)
        lines.append(
            f"{index}. {title} — {call_count} {_plural(call_count, 'звонок', 'звонка', 'звонков')}, "
            f"отвечено {int(source.get('answered') or 0)}, разговор {_fmt_duration(source.get('billsec'))}"
        )
    return lines


def _csv_bytes(items: list[dict]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow([
        "Время", "Откуда", "Имя источника", "Куда", "Имя назначения", "DID", "Статус",
        "Длительность, с", "Разговор, с", "Записей", "Линия входа", "Связка звонка",
    ])
    for group in items:
        legs = group.get("records") if isinstance(group.get("records"), list) else []
        first_leg = legs[0] if legs else {}
        duration, billsec = _duration_seconds(group)
        writer.writerow([
            group.get("start") or "",
            group.get("src_num") or "",
            group.get("src_name") or "",
            group.get("dst_num") or "",
            group.get("dst_name") or "",
            group.get("did") or "",
            _status_label(group.get("disposition")),
            duration,
            billsec,
            int(group.get("recording_count") or 0),
            first_leg.get("from_account") or "",
            group.get("linkedid") or "",
        ])
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def _party(name, number) -> str:
    title = str(name or "").strip() or str(number or "").strip() or "—"
    number = str(number or "").strip()
    if number and number != title:
        return f"{title} ({number})"
    return title


def _html_calls_table(items: list[dict]) -> str:
    if not items:
        return '<p style="margin:14px 0;color:#64748b">Звонков по выбранным фильтрам не найдено.</p>'
    rows = []
    for group in items:
        status = str(group.get("disposition") or "").strip().upper()
        duration, billsec = _duration_seconds(group)
        color = STATUS_COLORS.get(status, "#64748b")
        rows.append(
            "<tr>"
            f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;white-space:nowrap">{html.escape(_fmt_call_stamp(group.get("start")))}</td>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb">{html.escape(_party(group.get("src_name"), group.get("src_num")))}</td>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb">{html.escape(_party(group.get("dst_name"), group.get("dst_num")))}</td>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb">{html.escape(str(group.get("did") or "—"))}</td>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;color:{color};font-weight:600">{html.escape(_status_label(group.get("disposition")))}</td>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;text-align:right">{html.escape(_fmt_duration(duration))}</td>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;text-align:right">{html.escape(_fmt_duration(billsec))}</td>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;text-align:center">{int(group.get("recording_count") or 0)}</td>'
            "</tr>"
        )
    return (
        '<table style="width:100%;border-collapse:collapse;font-size:12px;color:#111827">'
        "<thead><tr>"
        + "".join(
            f'<th style="padding:7px 8px;border-bottom:2px solid #cbd5e1;text-align:left;background:#f8fafc">{html.escape(title)}</th>'
            for title in ("Время", "Откуда", "Куда", "DID", "Статус", "Длительность", "Разговор", "Зап.")
        )
        + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def build_call_report(server_name: str, filters: dict, collected: dict, summary: dict,
                      recipient: str = "") -> dict:
    """Собирает тему, text/html тело и CSV-вложение отчёта."""
    items = calls.sanitize_records({"records": collected.get("items") or []})
    total = int(collected.get("total") or len(items))
    scanned = len(items)
    truncated = total > scanned
    subject = f"MIKOcfg · Отчёт о звонках · {server_name} · {_fmt_date(filters.get('dateFrom'))} — {_fmt_date(filters.get('dateTo'))}"
    subject = " ".join(subject.split())[:240]
    filter_lines = _filter_lines(filters)
    breakdown = _disposition_breakdown(summary)
    top_lines = _top_sources_lines(summary)
    shown = items[:REPORT_TOP_CALLS]
    csv_name = f"calls_{filters.get('dateFrom')}_{filters.get('dateTo')}.csv"

    text_lines = [
        "MIKOcfg · Отчёт о звонках",
        f"Сервер MikoPBX: {server_name}",
        *filter_lines,
        "",
        f"Всего звонков: {total}",
        f"В сводке: {scanned}" + (" (выборка ограничена, см. примечание ниже)" if truncated else ""),
        f"Отвечено: {int(summary.get('answered') or 0)}",
        f"Без ответа: {int(summary.get('unanswered') or 0)}" + (f" ({breakdown})" if breakdown else ""),
        f"Время разговоров: {_fmt_duration(summary.get('total_billsec'))}",
        f"Среднее время разговора: {_fmt_duration(summary.get('avg_billsec'))}",
        f"Уникальных источников: {int(summary.get('unique_sources') or 0)}",
    ]
    if top_lines:
        text_lines += ["", "Топ источников:"] + top_lines
    if truncated:
        text_lines += [
            "",
            f"Примечание: сводка и CSV содержат {scanned} {_plural(scanned, 'звонок', 'звонка', 'звонков')} из {total}; сузьте период или фильтры для полного отчёта.",
        ]
    text_lines += ["", f"В письме — сводка и до {REPORT_TOP_CALLS} последних звонков; полный список — в CSV-вложении."]
    if shown:
        text_lines += [""]
        for index, group in enumerate(shown, 1):
            duration, billsec = _duration_seconds(group)
            text_lines.append(
                f"{index}. {_fmt_call_stamp(group.get('start'))} · {_party(group.get('src_name'), group.get('src_num'))} → "
                f"{_party(group.get('dst_name'), group.get('dst_num'))} · DID {group.get('did') or '—'} · "
                f"{_status_label(group.get('disposition'))} · {_fmt_duration(duration)} / разговор {_fmt_duration(billsec)} · "
                f"записей: {int(group.get('recording_count') or 0)}"
            )
    if recipient:
        text_lines += ["", f"Получатель: {recipient}"]
    text_lines += [
        "",
        "Открыть MIKOcfg: " + config.PUBLIC_URL,
        "Это автоматический отчёт MIKOcfg по журналу звонков MikoPBX.",
    ]
    text = "\n".join(text_lines)

    filter_html = "".join(f'<li style="margin:2px 0">{html.escape(line)}</li>' for line in filter_lines)
    kpi_style = "display:inline-block;min-width:130px;margin:0 8px 8px 0;padding:10px 12px;border:1px solid #dbe3ee;border-radius:8px;background:#f8fafc;font-size:12px"
    top_html = ""
    if top_lines:
        top_html = (
            '<h3 style="font-size:14px;margin:18px 0 6px;color:#0f172a">Топ источников</h3>'
            '<ol style="margin:0;padding-left:20px;font-size:12px;color:#334155;line-height:1.6">'
            + "".join(f"<li>{html.escape(line.split('. ', 1)[-1])}</li>" for line in top_lines)
            + "</ol>"
        )
    note_html = ""
    if truncated:
        note_html = (
            '<p style="margin:14px 0;padding:10px 12px;border:1px solid #f3d38a;border-radius:8px;background:#fffbeb;color:#7c4a03;font-size:12px">'
            f"Сводка и CSV содержат {scanned} {_plural(scanned, 'звонок', 'звонка', 'звонков')} из {total}. Сузьте период или фильтры, чтобы получить полный отчёт."
            "</p>"
        )
    html_body = (
        '<!doctype html><html lang="ru"><body style="margin:0;padding:20px;background:#f1f5f9;font-family:Arial,Helvetica,sans-serif;color:#111827">'
        '<div style="max-width:900px;margin:0 auto;padding:24px;background:#ffffff;border-radius:10px">'
        '<h2 style="margin:0 0 4px;font-size:20px;color:#0b4f6c">MIKOcfg · Отчёт о звонках</h2>'
        f'<p style="margin:0 0 14px;color:#64748b;font-size:12px">MikoPBX: {html.escape(server_name)}</p>'
        f'<ul style="margin:0 0 16px;padding-left:20px;font-size:12px;color:#334155;line-height:1.6">{filter_html}</ul>'
        '<div style="margin:10px 0 4px">'
        f'<span style="{kpi_style}">Всего звонков<br><b style="font-size:18px">{total}</b></span>'
        f'<span style="{kpi_style}">Отвечено<br><b style="font-size:18px">{int(summary.get("answered") or 0)}</b></span>'
        f'<span style="{kpi_style}">Без ответа<br><b style="font-size:18px">{int(summary.get("unanswered") or 0)}</b></span>'
        f'<span style="{kpi_style}">Время разговоров<br><b style="font-size:18px">{html.escape(_fmt_duration(summary.get("total_billsec")))}</b></span>'
        '</div>'
        f'<p style="margin:6px 0 0;color:#475569;font-size:12px">Без ответа: {html.escape(breakdown or "—")}. '
        f'Среднее время разговора: {html.escape(_fmt_duration(summary.get("avg_billsec")))}. '
        f'Уникальных источников: {int(summary.get("unique_sources") or 0)}.</p>'
        + note_html
        + top_html
        + '<h3 style="font-size:14px;margin:20px 0 8px;color:#0f172a">'
        + f"Звонки ({min(REPORT_TOP_CALLS, len(shown))} из {total})</h3>"
        + _html_calls_table(shown)
        + '<p style="margin:16px 0 0;color:#64748b;font-size:11px;line-height:1.6">'
        + f"Полный список (до {calls.SUMMARY_MAX_GROUPS} звонков) — в CSV-вложении <b>{html.escape(csv_name)}</b>. "
        + f'<a href="{html.escape(config.PUBLIC_URL, quote=True)}" style="color:#0b6d8f">Открыть MIKOcfg</a>.'
        + "</p></div></body></html>"
    )
    return {
        "subject": subject,
        "text": text,
        "html": html_body,
        "attachments": [(csv_name, "text/csv", _csv_bytes(items))],
        "filename": csv_name,
        "items_in_csv": len(items),
        "total": total,
        "scanned": scanned,
        "truncated": truncated,
        "summary": summary,
    }
