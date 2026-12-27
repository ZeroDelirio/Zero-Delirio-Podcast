"""Informe de diagnóstico de una ejecución con fallo."""
from contextvars import ContextVar
import json
from pathlib import Path
import traceback

from noticias.models import utc_now

_events = ContextVar("diagnostic_events", default=None)


def feedback(message, **details):
    events = _events.get()
    if events is not None:
        events.append({"at": utc_now().isoformat(), "message": message, **details})
        if len(events) > 200:
            del events[0]


def write_diagnostic(db, run_id, stage, events, error, trace=None):
    database = db.execute("PRAGMA database_list").fetchone()["file"]
    directory = Path(database).parent / "diagnostics"
    directory.mkdir(parents=True, exist_ok=True)
    rows = db.execute("SELECT stage,status,started_at,finished_at,details FROM run_stages "
                      "WHERE run_id=? ORDER BY position", (run_id,))
    lines = [f"# Zero Delirio · Diagnóstico de ejecución {run_id}", "",
             f"Fecha UTC {utc_now().isoformat()}", f"Etapa afectada {stage}", "",
             "## Error", "", str(error), "", "## Hitos", ""]
    for row in rows:
        lines.extend([f"### {row['stage']} · {row['status']}",
                      f"Inicio {row['started_at'] or '—'} · Fin {row['finished_at'] or '—'}",
                      "", "```json", row["details"], "```", ""])
    lines.extend(["## Feedback registrado", "", "```json",
                  json.dumps(events, ensure_ascii=False, indent=2), "```", ""])
    if trace:
        lines.extend(["## Traza técnica", "", "```text", trace, "```", ""])
    path = directory / f"run-{run_id}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
