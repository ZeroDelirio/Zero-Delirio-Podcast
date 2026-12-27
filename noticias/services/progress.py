"""Hitos persistentes de una ejecución."""
from contextlib import contextmanager
from datetime import datetime
import json
import logging
import sqlite3
import traceback

from noticias.models import utc_now
from noticias.services.diagnostics import _events, feedback, write_diagnostic

log = logging.getLogger(__name__)
STAGES = [
    ("collect", "Recopilación de noticias"),
    ("markets", "Cierres de mercados"),
    ("prepare", "Extracción de cuerpos"),
    ("rank", "Evaluación editorial"),
    ("select", "Selección y contraste"),
    ("save", "Guardado del informe"),
    ("podcast", "Guion del podcast"),
    ("audio", "Síntesis y montaje de audio"),
    ("publish", "Publicación del episodio"),
]


class Progress:
    @classmethod
    def resume(cls, store, run_id):
        instance = cls.__new__(cls)
        instance.db = store.db
        instance.run_id = run_id
        row = store.db.execute("SELECT data FROM run_feedback WHERE run_id=?", (run_id,)).fetchone()
        instance.events = json.loads(row["data"]) if row else []
        with store.db:
            store.db.executemany(
                "INSERT OR IGNORE INTO run_stages(run_id,stage,position,label,status,details) VALUES(?,?,?,?,?,?)",
                [(run_id, key, i, label, "pending", "{}") for i, (key, label) in enumerate(STAGES)])
        return instance

    def __init__(self, store, run_id):
        self.db = store.db
        self.run_id = run_id
        self.events = []
        with self.db:
            self.db.executemany(
                "INSERT INTO run_stages(run_id,stage,position,label,status,details) VALUES(?,?,?,?,?,?)",
                [(run_id, key, i, label, "pending", "{}") for i, (key, label) in enumerate(STAGES)])

    @contextmanager
    def stage(self, key):
        details = {}
        token = _events.set(self.events)
        feedback("Inicio de etapa", stage=key)
        with self.db:
            self.db.execute("UPDATE run_stages SET status='running',started_at=?,finished_at=NULL,details='{}' WHERE run_id=? AND stage=?",
                            (utc_now().isoformat(), self.run_id, key))
        try:
            yield details
        except BaseException as exc:
            self.finish(key, "failed", {**details, "error": str(exc)})
            feedback("Etapa fallida", stage=key, error=str(exc))
            self.save_feedback()
            write_diagnostic(self.db, self.run_id, key, self.events, exc, traceback.format_exc())
            raise
        else:
            self.finish(key, "warning" if details.get("warnings") else "ok", details)
            feedback("Fin de etapa", stage=key, details=details)
            self.save_feedback()
            if key == "podcast" and details.get("warnings"):
                write_diagnostic(self.db, self.run_id, key, self.events,
                                 "El guion terminó con avisos: " + str(details["warnings"]))
            if key == "publish" and details.get("publication_result"):
                write_diagnostic(self.db, self.run_id, key, self.events,
                                 json.dumps(details["publication_result"], ensure_ascii=False))
        finally:
            _events.reset(token)

    def update(self, key: str, details: dict):
        feedback("Progreso", stage=key, details=details)
        with self.db:
            self.db.execute("UPDATE run_stages SET details=? WHERE run_id=? AND stage=? AND status='running'",
                            (json.dumps(details, ensure_ascii=False), self.run_id, key))
        self.save_feedback()

    def save_feedback(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO run_feedback(run_id,data) VALUES(?,?)",
                            (self.run_id, json.dumps(self.events, ensure_ascii=False)))

    def finish(self, key, status, details):
        end = utc_now()
        with self.db:
            row = self.db.execute("SELECT started_at,label FROM run_stages WHERE run_id=? AND stage=?",
                                  (self.run_id, key)).fetchone()
            self.db.execute("UPDATE run_stages SET status=?,finished_at=?,details=? WHERE run_id=? AND stage=?",
                            (status, end.isoformat(), json.dumps(details, ensure_ascii=False), self.run_id, key))
        duration = (end - datetime.fromisoformat(row["started_at"])).total_seconds()
        log.info("Hito %s · %s · %.1f s", row["label"], status, duration)

    def skip(self, key: str):
        with self.db:
            self.db.execute("UPDATE run_stages SET status='skipped' WHERE run_id=? AND stage=?",
                            (self.run_id, key))

    def skip_pending(self):
        with self.db:
            self.db.execute("UPDATE run_stages SET status='skipped' WHERE run_id=? AND status='pending'",
                            (self.run_id,))

    def diagnostic(self, stage, error):
        return write_diagnostic(self.db, self.run_id, stage, self.events, error)


def read_status(path: str, run_id: int | None = None) -> dict:
    from pathlib import Path
    if not Path(path).exists():
        raise ValueError("La base de datos aún no existe")
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        if run_id is None:
            row = db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        else:
            row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise ValueError("No hay ejecuciones disponibles")
        stages = []
        for item in db.execute("SELECT * FROM run_stages WHERE run_id=? ORDER BY position", (row["id"],)):
            stage = dict(item)
            stage["details"] = json.loads(stage["details"])
            stages.append(stage)
        return {"run": dict(row), "stages": stages}
    finally:
        db.close()


STATUS_LABELS = {"pending": "Pendiente", "running": "En curso", "ok": "Completo",
                 "warning": "Con avisos", "failed": "Fallido", "skipped": "Omitido"}
DETAIL_LABELS = {"articles": "artículos", "indices": "índices", "candidates": "candidatos",
                 "article_extracts": "textos extraídos", "processed": "procesados",
                 "evaluated": "evaluados", "total": "total", "recent_candidates": "novedades",
                 "stories": "noticias", "corroborated": "corroboradas", "segments": "segmentos",
                 "phase": "fase"}


def duration(seconds: float) -> str:
    seconds = max(0, seconds)
    minutes, remainder = divmod(seconds, 60)
    if minutes:
        hours, minutes = divmod(int(minutes), 60)
        return f"{hours}h {minutes:02d}m {remainder:04.1f}s" if hours else f"{minutes}m {remainder:04.1f}s"
    return f"{seconds:.1f}s"


def render_status(data: dict) -> str:
    run = data["run"]
    now = utc_now()
    start = datetime.fromisoformat(run["started_at"])
    end = datetime.fromisoformat(run["finished_at"]) if run["finished_at"] else now
    state = STATUS_LABELS.get(run["status"], run["status"])
    production = [s for s in data["stages"] if s["stage"] in ("audio", "publish")]
    if run["status"] == "ok" and production:
        statuses = {s["status"] for s in production}
        if "failed" in statuses:
            state = "Producción fallida"
        elif "running" in statuses or "pending" in statuses:
            state = "Producción pendiente"
        elif "warning" in statuses:
            state = "Producción con avisos"
        if any(s["status"] == "running" for s in production):
            end = now
        else:
            for stage in production:
                if stage["finished_at"]:
                    end = max(end, datetime.fromisoformat(stage["finished_at"]))
    lines = [f"Informe #{run['id']}  |  {state}  |  {duration((end-start).total_seconds())}",
             "", "HITO                         ESTADO       DURACIÓN    DETALLES"]
    for stage in data["stages"]:
        elapsed = "—"
        if stage["started_at"]:
            finish = datetime.fromisoformat(stage["finished_at"]) if stage["finished_at"] else now
            elapsed = duration((finish-datetime.fromisoformat(stage["started_at"])).total_seconds())
        values = stage["details"]
        details = ", ".join(f"{DETAIL_LABELS.get(k, k)}={v}" for k, v in values.items()
                            if isinstance(v, (str, int, float)))
        if isinstance(values.get("warnings"), list):
            details += (", " if details else "") + f"avisos={len(values['warnings'])}"
        if values.get("total"):
            done = values.get("evaluated", values.get("processed"))
            if isinstance(done, int):
                details += f"  ({100 * done / values['total']:.0f}%)"
        label = STATUS_LABELS.get(stage["status"], stage["status"])
        lines.append(f"{stage['label']:<28} {label:<12} {elapsed:>9}   {details}")
    if not data["stages"]:
        lines.append("Esta ejecución anterior no registró hitos.")
    if run.get("error"):
        lines.append(f"Error: {run['error']}")
    return "\n".join(lines)


def read_podcast_status(path: str, episode_id: int | None = None) -> dict:
    from pathlib import Path
    if not Path(path).exists():
        raise ValueError("La base de datos aún no existe")
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        if episode_id is None:
            row = db.execute("SELECT id,run_id,started_at,finished_at,status,phase,processed,total,error "
                             "FROM podcast_runs ORDER BY id DESC LIMIT 1").fetchone()
        else:
            row = db.execute("SELECT id,run_id,started_at,finished_at,status,phase,processed,total,error "
                             "FROM podcast_runs WHERE id=?", (episode_id,)).fetchone()
        if not row:
            raise ValueError("No hay guiones disponibles")
        return dict(row)
    finally:
        db.close()


def render_podcast_status(data: dict) -> str:
    end = datetime.fromisoformat(data["finished_at"]) if data["finished_at"] else utc_now()
    elapsed = duration((end - datetime.fromisoformat(data["started_at"])).total_seconds())
    phases = {"plan": "Planificación", "write": "Redacción", "review": "Revisión",
              "completed": "Segmentos completados", "finished": "Finalizado"}
    state = STATUS_LABELS.get(data["status"], data["status"])
    counter = "Noticias planificadas" if data["phase"] == "plan" else "Segmentos completados"
    lines = [f"Guion #{data['id']}  |  Informe #{data['run_id']}  |  {state}  |  {elapsed}",
             f"Fase  {phases.get(data['phase'], data['phase'])}",
             f"{counter}  {data['processed']}/{data['total']}"]
    if data["error"]:
        lines.append(f"Error  {data['error']}")
    return "\n".join(lines)
