"""Persistencia SQLite con instantáneas de cada ejecución."""
import json
from pathlib import Path
import sqlite3

from noticias.models import Article, Story, utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
 id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT,
 status TEXT NOT NULL, model TEXT NOT NULL, scheduled_day TEXT UNIQUE, error TEXT
);
CREATE TABLE IF NOT EXISTS articles (
 run_id INTEGER NOT NULL REFERENCES runs(id), id TEXT NOT NULL,
 url TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, body_kind TEXT NOT NULL,
 source TEXT NOT NULL, publisher TEXT NOT NULL, published_at TEXT NOT NULL,
 collected_at TEXT NOT NULL, origin TEXT NOT NULL,
 PRIMARY KEY (run_id, id)
);
CREATE TABLE IF NOT EXISTS stories (
 run_id INTEGER NOT NULL, article_id TEXT NOT NULL, position INTEGER NOT NULL,
 importance INTEGER NOT NULL, importance_reason TEXT NOT NULL, summary TEXT NOT NULL,
 event_date TEXT, verification TEXT NOT NULL, verification_reason TEXT NOT NULL,
 evidence_ids TEXT NOT NULL, related_ids TEXT NOT NULL,
 PRIMARY KEY (run_id, article_id),
 FOREIGN KEY (run_id, article_id) REFERENCES articles(run_id, id)
);
CREATE TABLE IF NOT EXISTS production_state (
 run_id INTEGER NOT NULL REFERENCES runs(id), episode_id INTEGER NOT NULL,
 data TEXT NOT NULL, PRIMARY KEY(run_id, episode_id)
);
CREATE TABLE IF NOT EXISTS run_feedback (
 run_id INTEGER PRIMARY KEY REFERENCES runs(id), data TEXT NOT NULL
);

"""


def recent_titles_from(db, run_id: int | None, limit: int):
    rows = db.execute(
        "SELECT data FROM podcast_runs WHERE status='ok' AND (? IS NULL OR run_id<>?) "
        "ORDER BY id DESC LIMIT ?", (run_id, run_id, limit * 3))
    titles, runs = [], set()
    for row in rows:
        data = json.loads(row["data"] or "{}")
        run = data.get("run_id")
        if run in runs or not data.get("episode_title"):
            continue
        runs.add(run)
        titles.append(data["episode_title"])
        if len(titles) >= limit:
            break
    return titles


class Store:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2, 3, 4, 5, 6):
            raise ValueError(f"Versión de base de datos no admitida: {version}")
        self.db.executescript(SCHEMA)
        if version < 2:
            with self.db:
                self.db.execute("ALTER TABLE articles ADD COLUMN \"references\" TEXT NOT NULL DEFAULT '[]'")
                self.db.execute("ALTER TABLE stories ADD COLUMN information_origin TEXT NOT NULL DEFAULT ''")
                self.db.execute("ALTER TABLE stories ADD COLUMN origin_urls TEXT NOT NULL DEFAULT '[]'")
                self.db.execute("PRAGMA user_version = 2")
        if version < 3:
            with self.db:
                self.db.execute("ALTER TABLE stories ADD COLUMN central_claim TEXT NOT NULL DEFAULT ''")
                self.db.execute("PRAGMA user_version = 3")
        if version < 4:
            with self.db:
                self.db.execute("ALTER TABLE articles ADD COLUMN topic_hint TEXT NOT NULL DEFAULT 'general'")
                for name, definition in (
                    ("headline", "TEXT NOT NULL DEFAULT ''"),
                    ("topic", "TEXT NOT NULL DEFAULT 'other'"),
                    ("development_kind", "TEXT NOT NULL DEFAULT 'unknown'"),
                    ("development_date", "TEXT"),
                    ("development_quote", "TEXT NOT NULL DEFAULT ''"),
                    ("same_event_ids", "TEXT NOT NULL DEFAULT '[]'"),
                    ("source_notes", "TEXT NOT NULL DEFAULT '[]'")
                ):
                    self.db.execute(f"ALTER TABLE stories ADD COLUMN {name} {definition}")
                self.db.execute("PRAGMA user_version = 4")

        if version < 5:
            with self.db:
                self.db.execute("""CREATE TABLE IF NOT EXISTS run_stages (
                    run_id INTEGER NOT NULL REFERENCES runs(id), stage TEXT NOT NULL,
                    position INTEGER NOT NULL, label TEXT NOT NULL, status TEXT NOT NULL,
                    started_at TEXT, finished_at TEXT, details TEXT NOT NULL,
                    PRIMARY KEY(run_id, stage))""")
                self.db.execute("""CREATE TABLE IF NOT EXISTS market_snapshots (
                    run_id INTEGER NOT NULL REFERENCES runs(id), symbol TEXT NOT NULL,
                    data TEXT NOT NULL, PRIMARY KEY(run_id, symbol))""")
                self.db.execute("PRAGMA user_version = 5")

        if version < 6:
            with self.db:
                self.db.execute("""CREATE TABLE IF NOT EXISTS podcast_runs (
                    id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id),
                    started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
                    phase TEXT NOT NULL, processed INTEGER NOT NULL DEFAULT 0,
                    total INTEGER NOT NULL DEFAULT 0, data TEXT, error TEXT)""")
                self.db.execute("PRAGMA user_version = 6")

    def close(self):
        self.db.close()

    def production_state(self, run_id, episode_id):
        row = self.db.execute("SELECT data FROM production_state WHERE run_id=? AND episode_id=?",
                              (run_id, episode_id)).fetchone()
        return json.loads(row["data"]) if row else {}

    def save_production_state(self, run_id, episode_id, state):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO production_state VALUES(?,?,?)",
                            (run_id, episode_id, json.dumps(state, ensure_ascii=False)))

    def start(self, model: str, scheduled_day: str | None = None) -> int:
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO runs(started_at,status,model,scheduled_day) VALUES(?,?,?,?)",
                (utc_now().isoformat(), "running", model, scheduled_day))
            return cursor.lastrowid

    def completed_day(self, day: str) -> bool:
        return self.db.execute("SELECT 1 FROM runs WHERE scheduled_day=? AND status='ok'",
                               (day,)).fetchone() is not None

    def fail(self, run_id: int, error: str):
        with self.db:
            self.db.execute("UPDATE runs SET status='failed',finished_at=?,error=?,scheduled_day=NULL WHERE id=?",
                            (utc_now().isoformat(), error, run_id))

    def save_markets(self, run_id: int, snapshots: list[dict]):
        with self.db:
            self.db.executemany("INSERT INTO market_snapshots VALUES(?,?,?)",
                                [(run_id, s["symbol"], json.dumps(s, ensure_ascii=False)) for s in snapshots])

    def save(self, run_id: int, articles: list[Article], stories: list[Story], complete: bool = True):
        with self.db:
            self.db.executemany(
                'INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                [(run_id, a.id, a.url, a.title, a.body, a.body_kind, a.source,
                  a.publisher, a.published_at, a.collected_at, a.origin, json.dumps(a.references), a.topic_hint) for a in articles])
            self.db.executemany(
                "INSERT INTO stories VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(run_id, s.article.id, i, s.importance, s.importance_reason, s.summary,
                  s.event_date, s.verification, s.verification_reason,
                  json.dumps(s.evidence_ids), json.dumps([a.id for a in s.related]),
                  s.information_origin, json.dumps(s.origin_urls), s.central_claim,
                  s.headline, s.topic, s.development_kind, s.development_date, s.development_quote,
                  json.dumps(s.same_event_ids), json.dumps(s.source_notes))
                 for i, s in enumerate(stories, 1)])
            if complete:
                self.db.execute("UPDATE runs SET status='ok',finished_at=? WHERE id=?",
                                (utc_now().isoformat(), run_id))

    def finish_run(self, run_id: int):
        with self.db:
            self.db.execute("UPDATE runs SET status='ok',finished_at=? WHERE id=?",
                            (utc_now().isoformat(), run_id))

    def start_podcast(self, run_id: int) -> int:
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO podcast_runs(run_id,started_at,status,phase) VALUES(?,?,'running','plan')",
                (run_id, utc_now().isoformat()))
            return cursor.lastrowid

    def podcast_data(self, episode_id: int) -> dict:
        row = self.db.execute("SELECT data FROM podcast_runs WHERE id=? AND status='ok'",
                              (episode_id,)).fetchone()
        if not row or not row["data"]:
            raise ValueError("Guion inexistente o incompleto")
        return json.loads(row["data"])

    def recent_titles(self, run_id: int | None, limit: int = 14) -> list[str]:
        return recent_titles_from(self.db, run_id, limit)

    def podcast_progress(self, episode_id: int, phase: str, processed: int, total: int):
        with self.db:
            self.db.execute("UPDATE podcast_runs SET phase=?,processed=?,total=? WHERE id=?",
                            (phase, processed, total, episode_id))

    def finish_podcast(self, episode_id: int, data: dict | None = None, error: str | None = None):
        with self.db:
            self.db.execute("UPDATE podcast_runs SET status=?,phase=?,finished_at=?,data=?,error=? WHERE id=?",
                            ("failed" if error else "ok", "finished", utc_now().isoformat(),
                             json.dumps(data, ensure_ascii=False) if data else None, error, episode_id))

    def export(self, run_id: int | None = None, allow_running: bool = False) -> dict:
        if run_id is None:
            row = self.db.execute("SELECT id FROM runs WHERE status='ok' ORDER BY id DESC LIMIT 1").fetchone()
            if not row:
                raise ValueError("No hay ejecuciones completadas")
            run_id = row["id"]
        run = self.db.execute("SELECT * FROM runs WHERE id=? AND (status='ok' OR (? AND status='running'))",
                              (run_id, allow_running)).fetchone()
        if not run:
            raise ValueError("Ejecución inexistente o incompleta")
        articles = {r["id"]: dict(r) for r in self.db.execute(
            "SELECT * FROM articles WHERE run_id=?", (run_id,))}
        for article in articles.values():
            article.pop("run_id")
            article["references"] = json.loads(article["references"])
        stories = []
        for row in self.db.execute("SELECT * FROM stories WHERE run_id=? ORDER BY position", (run_id,)):
            story = dict(row)
            story.pop("run_id")
            story["origin_urls"] = json.loads(story["origin_urls"])
            story["same_event_ids"] = json.loads(story["same_event_ids"])
            story["source_notes"] = json.loads(story["source_notes"])
            article = articles[story.pop("article_id")]
            story["source_notes"] = [
                {**note, "source": articles[note["source_id"]]["source"],
                 "url": articles[note["source_id"]]["url"]}
                for note in story["source_notes"] if note.get("source_id") in articles
            ]
            evidence = json.loads(story.pop("evidence_ids"))
            related = json.loads(story.pop("related_ids"))
            source_title = article["title"]
            stories.append({**article, **story, "source_title": source_title,
                            "title": story["headline"] or source_title, "evidence_ids": evidence,
                            "related_sources": [articles[i] for i in related],
                            "evidence": [articles[i] for i in evidence]})
        markets = [json.loads(row[0]) for row in self.db.execute(
            "SELECT data FROM market_snapshots WHERE run_id=? ORDER BY symbol", (run_id,))]
        stages = []
        for row in self.db.execute("SELECT * FROM run_stages WHERE run_id=? ORDER BY position", (run_id,)):
            stage = dict(row)
            stage["details"] = json.loads(stage["details"])
            stages.append(stage)
        episode = self.db.execute(
            "SELECT data FROM podcast_runs WHERE run_id=? AND status='ok' ORDER BY id DESC LIMIT 1",
            (run_id,)).fetchone()
        return {"run": dict(run), "markets": markets, "stages": stages, "stories": stories,
                "podcast": json.loads(episode["data"]) if episode else None}
