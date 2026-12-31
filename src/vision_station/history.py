"""Read-only inspection history and operator dashboard rendering."""
from __future__ import annotations

from datetime import datetime
from html import escape
import json
from pathlib import Path
import sqlite3


def _read_only_connection(path: Path):
    resolved = Path(path).resolve()
    if not resolved.is_file():
        raise FileNotFoundError(resolved)
    # Windows paths may contain characters (notably '#') that are meaningful
    # in SQLite URI filenames. Open the existing file normally, then enforce
    # read-only behavior at the connection level.
    connection = sqlite3.connect(str(resolved))
    connection.execute("PRAGMA query_only=ON")
    return connection


def _record(row):
    request_id, session_id, status, created_at, completed_at, acknowledged_at, result_json = row
    result = json.loads(result_json) if result_json else {}
    return {"request_id": request_id, "session_id": session_id, "status": status,
            "created_at": created_at, "completed_at": completed_at,
            "acknowledged_at": acknowledged_at, **result}


def read_history(path: Path, limit: int = 100, decision: str | None = None):
    """Read recent journal rows without acquiring the station lease."""
    if limit <= 0:
        raise ValueError("History limit must be positive")
    if decision is not None and decision not in {"PASS", "FAIL", "ERROR"}:
        raise ValueError("Decision must be PASS, FAIL or ERROR")
    connection = _read_only_connection(path)
    try:
        where = "WHERE json_extract(result_json, '$.decision') = ?" if decision else ""
        parameters = [decision] if decision else []
        rows = connection.execute(
            f"SELECT request_id, session_id, status, created_at, completed_at, "
            f"acknowledged_at, result_json FROM requests {where} "
            "ORDER BY created_at DESC LIMIT ?", (*parameters, limit)).fetchall()
        return [_record(row) for row in rows]
    finally:
        connection.close()


def dashboard_data(path: Path, limit: int = 100, decision: str | None = None):
    records = read_history(path, limit, decision)
    all_records = read_history(path, 100000)
    counts = {name: sum(record.get("decision") == name for record in all_records)
              for name in ("PASS", "FAIL", "ERROR")}
    pending = sum(record["status"] == "result_ready" for record in all_records)
    busy = sum(record["status"] == "busy" for record in all_records)
    interrupted = sum(record["status"] == "interrupted" for record in all_records)
    errors = [record for record in all_records if record.get("decision") == "ERROR"]
    storage_faults = sum("journal" in record.get("reason", "").lower()
                         or "storage" in record.get("reason", "").lower() for record in errors)
    communication_faults = sum(any(word in record.get("reason", "").lower()
                                   for word in ("heartbeat", "acknowledgement", "controller"))
                               for record in errors)
    state = "Busy" if busy else "ResultReady" if pending else "Fault" if interrupted else "Idle"
    return {"journal": str(Path(path).resolve()), "journal_online": True,
            "station_state": state, "pending_acknowledgements": pending,
            "communication_faults": communication_faults, "storage_faults": storage_faults,
            "interrupted_requests": interrupted, "counts": counts, "records": records,
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds")}


def _image_href(value):
    if not value:
        return ""
    try:
        return Path(value).resolve().as_uri()
    except (OSError, ValueError):
        return ""


def render_html(data):
    cards = "".join(f'<div class="card"><span>{escape(label)}</span><strong>{value}</strong></div>'
                    for label, value in (("Station", data["station_state"]),
                                         ("PASS", data["counts"]["PASS"]),
                                         ("FAIL", data["counts"]["FAIL"]),
                                         ("ERROR", data["counts"]["ERROR"]),
                                         ("Pending acknowledgement", data["pending_acknowledgements"]),
                                         ("Communication faults", data["communication_faults"]),
                                         ("Storage faults", data["storage_faults"])))
    rows = []
    for record in data["records"]:
        image = _image_href(record.get("annotated_image"))
        image_cell = f'<a href="{escape(image)}">open image</a>' if image else "—"
        missing = ", ".join(record.get("missing", [])) or "—"
        timing = f'acq {record.get("acquisition_ms", "—")} ms / proc {record.get("processing_ms", "—")} ms'
        values = (escape(record.get("created_at", "")),
                  f'<span class="decision {escape(record.get("decision", "UNKNOWN"))}">{escape(record.get("decision", "UNKNOWN"))}</span>',
                  escape(record.get("request_id", "")), escape(record.get("status", "")),
                  escape(record.get("reason", "")), escape(missing), escape(timing), image_cell)
        rows.append("<tr>" + "".join(f"<td>{value}</td>" for value in values) + "</tr>")
    table = "\n".join(rows) or '<tr><td colspan="8">No inspections recorded.</td></tr>'
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vision Inspection Station</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;background:#f4f6f8;color:#18212b;margin:2rem}} h1{{margin-bottom:.25rem}} .muted{{color:#687582;font-size:.9rem}} .cards{{display:flex;flex-wrap:wrap;gap:.75rem;margin:1.5rem 0}} .card{{background:white;border:1px solid #dce2e7;border-radius:8px;padding:.8rem 1rem;min-width:145px}} .card span{{display:block;color:#687582;font-size:.8rem}} .card strong{{font-size:1.35rem}} table{{border-collapse:collapse;background:white;width:100%;font-size:.88rem}} th,td{{border-bottom:1px solid #e6eaed;padding:.65rem;text-align:left;vertical-align:top}} th{{background:#e9eef2}} .decision{{font-weight:700}} .PASS{{color:#087f3e}} .FAIL{{color:#b54708}} .ERROR{{color:#b42318}}
</style></head><body><h1>Vision Inspection Station</h1><div class="muted">Read-only journal view · generated {escape(data["generated_at"])} · {escape(data["journal"])}</div><section class="cards">{cards}</section><h2>Recent inspections</h2><table><thead><tr><th>Created</th><th>Decision</th><th>Request ID</th><th>Status</th><th>Reason</th><th>Missing positions</th><th>Timing</th><th>Annotated image</th></tr></thead><tbody>{table}</tbody></table></body></html>'''


def write_dashboard(journal: Path, output: Path, limit: int = 100, decision: str | None = None):
    data = dashboard_data(journal, limit, decision)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_html(data), encoding="utf-8")
    return data
