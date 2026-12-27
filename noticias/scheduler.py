"""Programador local diario. Debe permanecer en ejecución."""
from contextlib import contextmanager
from datetime import datetime
import logging
import os
from pathlib import Path
import time
from zoneinfo import ZoneInfo

from noticias.pipeline import run
from noticias.services.storage import Store

log = logging.getLogger(__name__)


@contextmanager
def scheduler_lock(database: str):
    path = Path(database + ".scheduler.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if path.stat().st_size == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def recover(store: Store):
    with store.db:
        store.db.execute(
            "UPDATE run_stages SET status='failed',finished_at=COALESCE(finished_at,strftime('%Y-%m-%dT%H:%M:%f+00:00','now')) "
            "WHERE status='running' AND run_id IN (SELECT id FROM runs WHERE status='running' AND scheduled_day IS NOT NULL)")
        store.db.execute(
            "UPDATE run_stages SET status='skipped' WHERE status='pending' AND run_id IN "
            "(SELECT id FROM runs WHERE status='running' AND scheduled_day IS NOT NULL)")
        store.db.execute(
            "UPDATE runs SET status='failed', scheduled_day=NULL, error='Programador interrumpido' "
            "WHERE status='running' AND scheduled_day IS NOT NULL")


def daily(config: dict):
    app = config["app"]
    day = datetime.now(ZoneInfo(app["timezone"])).date().isoformat()
    with scheduler_lock(app["database"]):
        store = Store(app["database"])
        try:
            recover(store)
            if config.get("audio", {}).get("enabled"):
                from noticias.services.production import resume_pending
                pending = store.db.execute(
                    "SELECT r.id FROM runs r JOIN run_stages s ON s.run_id=r.id "
                    "WHERE r.status='ok' AND r.scheduled_day IS NOT NULL AND s.stage='publish' "
                    "AND s.status IN ('pending','running','failed','warning') ORDER BY r.id"
                ).fetchall()
                for previous in pending:
                    try:
                        resume_pending(config, store, previous["id"])
                    except Exception:
                        log.exception("No se pudo reanudar la producción %s", previous["id"])
            if not store.completed_day(day):
                return run(config, store, day)
            row = store.db.execute("SELECT id FROM runs WHERE scheduled_day=? AND status='ok'", (day,)).fetchone()
            if row and config.get("audio", {}).get("enabled"):
                from noticias.services.production import resume_pending
                resume_pending(config, store, row["id"])
            return None
        finally:
            store.close()


def serve(config: dict):
    app = config["app"]
    zone = ZoneInfo(app["timezone"])
    log.info("Programador activo a las 06:00 (%s)", zone)
    while True:
        now = datetime.now(zone)
        if now.hour >= 6:
            try:
                daily(config)
            except Exception:
                log.exception("Falló la ejecución diaria. Se reintentará en 15 minutos")
                time.sleep(900)
                continue
        time.sleep(30 if now.hour < 6 else 60)
