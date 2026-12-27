"""Regenera data/public/feed.xml desde los registros de data/public/items/ sin publicar nada."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from noticias.adapters.publishing import build_feed
from noticias.config import load_config


def collect_items(items_dir: Path) -> list[dict]:
    """Conserva solo la revisión más reciente de cada ejecución."""
    latest: dict[int, tuple[int, dict]] = {}
    for path in sorted(items_dir.glob("*.json")):
        entry = json.loads(path.read_text(encoding="utf-8"))
        # Los registros antiguos identificaban la ejecución en el nombre del archivo (run-episode).
        run = int(entry.get("run_id", path.stem.split("-")[0]))
        revision = int(entry.get("episode_id", path.stem.split("-")[-1]))
        if run not in latest or revision > latest[run][0]:
            latest[run] = (revision, entry)
    return [entry for _, entry in latest.values()]


def main():
    publishing = load_config(str(ROOT / "config.toml"))["publishing"]
    directory = Path(publishing["directory"])
    items_dir = directory / "items"
    if not items_dir.is_dir():
        raise SystemExit(f"No existe {items_dir}")
    items = collect_items(items_dir)
    if not items:
        raise SystemExit(f"Sin registros de episodios en {items_dir}")
    feed = build_feed(publishing, items)
    tmp = directory / "feed.tmp.xml"
    tmp.write_bytes(feed)
    os.replace(tmp, directory / "feed.xml")
    print(f"feed.xml regenerado con {len(items)} episodios en {directory / 'feed.xml'}")


if __name__ == "__main__":
    main()