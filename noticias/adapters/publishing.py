"""Publicación de un feed RSS y sus archivos mediante almacenamiento local o WebDAV."""
from datetime import datetime
from email.utils import format_datetime
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
from urllib.parse import quote, urlparse
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from noticias.adapters.ming_worker import atomic_json
from noticias.services.episode_format import clean_title, is_placeholder_title

ITUNES = "http://www.itunes.com/dtds/podcast-1.0.dtd"
ET.register_namespace("itunes", ITUNES)


def atomic_copy(source, target):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    shutil.copyfile(source, tmp)
    os.replace(tmp, target)


def build_feed(config, items):
    root = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(root, "channel")
    base = config.get("public_base_url", "").rstrip("/")
    for tag, value in (("title", config["title"]), ("description", config["description"]),
                       ("language", config["language"]), ("link", base or "https://example.invalid/")):
        ET.SubElement(channel, tag).text = value
    ET.SubElement(channel, f"{{{ITUNES}}}explicit").text = "false"
    if config.get("author"):
        ET.SubElement(channel, f"{{{ITUNES}}}author").text = config["author"]
    if config.get("image_url"):
        ET.SubElement(channel, f"{{{ITUNES}}}image", {"href": config["image_url"]})
    for item in sorted(items, key=lambda x: x["published_at"], reverse=True):
        node = ET.SubElement(channel, "item")
        for tag, value in (("title", item["title"]), ("description", item["description"]),
                           ("pubDate", format_datetime(datetime.fromisoformat(item["published_at"])))):
            ET.SubElement(node, tag).text = value
        ET.SubElement(node, "guid", {"isPermaLink": "false"}).text = item["guid"]
        url = base + "/" + quote(item["filename"]) if base else Path(item["local_audio"]).as_uri()
        ET.SubElement(node, "enclosure", {"url": url, "length": str(item["bytes"]),
                                         "type": "audio/mpeg"})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def webdav_put(config, filename, content, content_type):
    base = config["webdav_url"].rstrip("/")
    if urlparse(base).scheme != "https":
        raise ValueError("WebDAV requiere una URL HTTPS")
    headers = {"Content-Type": content_type}
    prefix = config.get("credential_prefix", "PODCAST_WEBDAV")
    user, password = os.environ.get(prefix + "_USER"), os.environ.get(prefix + "_PASSWORD")
    if user is not None and password is not None:
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        headers["Authorization"] = "Basic " + token
    request = Request(base + "/" + quote(filename), data=content, headers=headers, method="PUT")
    with urlopen(request, timeout=120) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError(f"WebDAV devolvió {response.status}")


def merge_remote_feed(config, feed):
    """Conserva episodios remotos al publicar desde el banco."""
    url = config["public_base_url"].rstrip("/") + "/feed.xml"
    try:
        with urlopen(url, timeout=30) as response:
            existing = ET.fromstring(response.read())
    except HTTPError as exc:
        if exc.code == 404 and config.get("allow_new_feed", False):
            return feed
        raise ValueError("No se pudo leer el RSS remoto existente") from exc
    old_channel, new_channel = existing.find("channel"), ET.fromstring(feed).find("channel")
    if old_channel is None or new_channel is None:
        raise ValueError("RSS remoto inválido")
    for item in reversed(new_channel.findall("item")):
        guid = item.findtext("guid")
        for old in list(old_channel.findall("item")):
            if old.findtext("guid") == guid:
                old_channel.remove(old)
        first = old_channel.find("item")
        position = list(old_channel).index(first) if first is not None else len(old_channel)
        old_channel.insert(position, item)
    return ET.tostring(existing, encoding="utf-8", xml_declaration=True)


def publish(config, episode, audio, created_at):
    if config["provider"] == "disabled":
        return {"status": "disabled"}
    directory = Path(config["directory"])
    items_dir = directory / "items"
    items_dir.mkdir(parents=True, exist_ok=True)
    title = clean_title(episode.get("episode_title", ""))
    if is_placeholder_title(title):
        title = ""
    filename = f"{title}.mp3" if title else f"episodio-{episode['run_id']}-{episode['episode_id']}.mp3"
    if config.get("test_suffix"):
        filename = f"{Path(filename).stem} - prueba {config['test_suffix']}.mp3"
    # Dos días pueden compartir título. Conserva los archivos de episodios anteriores.
    for path in items_dir.glob("*.json"):
        previous = json.loads(path.read_text(encoding="utf-8"))
        if previous.get("filename") == filename and previous.get("run_id") != episode["run_id"]:
            filename = f"{title} - {episode['run_id']}.mp3"
            break
    target = directory / filename
    atomic_copy(audio["mp3"], target)
    namespace = config.get("guid_namespace")
    guid = (f"urn:zero-delirio:{namespace}:{episode['run_id']}" if namespace
            else f"urn:noticias:episode:{episode['run_id']}")
    item = {"guid": guid,
            "run_id": episode["run_id"], "episode_id": episode["episode_id"],
            "title": title or f"Noticias internacionales · {created_at[:10]}",
            "description": "Informativo de noticias internacionales. Voces sintéticas generadas con IA.",
            "published_at": created_at, "filename": filename, "bytes": target.stat().st_size,
            "local_audio": str(target.resolve())}
    if audio.get("notes") and Path(audio["notes"]).is_file():
        notes = Path(audio["notes"]).read_text(encoding="utf-8").splitlines()
        item["description"] += "\n\n" + "\n".join(notes[2:])
    else:
        sources = {}
        for source in episode.get("sources", {}).values():
            if source.get("url"):
                sources[source["url"]] = source.get("source", source["url"])
        if sources:
            item["description"] += "\n\nFuentes\n" + "\n".join(
                f"{name} · {url}" for url, name in sources.items())
    atomic_json(items_dir / f"{episode['run_id']}-{episode['episode_id']}.json", item)
    latest = {}
    for path in items_dir.glob("*.json"):
        entry = json.loads(path.read_text(encoding="utf-8"))
        # Los registros antiguos identificaban la ejecución en el nombre del archivo.
        run = entry.get("run_id", int(path.stem.split("-")[0]))
        revision = entry.get("episode_id", int(path.stem.split("-")[-1]))
        if run not in latest or revision > latest[run][0]:
            latest[run] = (revision, entry)
    items = [entry for _, entry in latest.values()]
    feed = build_feed(config, items)
    tmp = directory / "feed.tmp.xml"
    tmp.write_bytes(feed)
    os.replace(tmp, directory / "feed.xml")
    public = config.get("public_base_url", "").rstrip("/")
    if not public:
        return {"status": "staged", "feed": str(directory / "feed.xml"),
                "reason": "Falta public_base_url y alojamiento público"}
    if urlparse(public).scheme != "https":
        raise ValueError("La URL pública del feed debe usar HTTPS")
    if config["provider"] == "webdav":
        remote_feed = merge_remote_feed(config, feed) if config.get("preserve_remote_feed") else feed
        receipts_path = directory / ".webdav-receipts.json"
        receipts = json.loads(receipts_path.read_text()) if receipts_path.exists() else {}
        destination = config["webdav_url"].rstrip("/")
        for entry in items:
            file = Path(entry["local_audio"])
            content = file.read_bytes()
            key = destination + "/" + entry["filename"]
            checksum = hashlib.sha256(content).hexdigest()
            if receipts.get(key) != checksum:
                webdav_put(config, entry["filename"], content, "audio/mpeg")
                receipts[key] = checksum
                atomic_json(receipts_path, receipts)
        webdav_put(config, "feed.xml", remote_feed, "application/rss+xml")
        return {"status": "published", "feed": public + "/feed.xml"}
    if config["provider"] == "github-pages":
        # El empuje del repositorio lo hace scripts/publish-github-pages.sh.
        return {"status": "prepared", "feed": public + "/feed.xml",
                "reason": "Archivos preparados para GitHub Pages; ejecute scripts/publish-github-pages.sh"}
    # El directorio debe estar servido por el alojamiento configurado.
    return {"status": "prepared", "feed": public + "/feed.xml",
            "reason": "Archivos preparados para el servidor público"}


def publish_targets(config, episode, audio, created_at, selected=None):
    """Publica de forma independiente en cada destino configurado."""
    targets = config.get("targets")
    if not targets:
        if selected is not None and "principal" not in selected:
            return {"status": "disabled", "targets": {}}
        return publish(config, episode, audio, created_at)
    names = {target["name"] for target in targets}
    if selected is not None and set(selected) - names:
        raise ValueError("Destino de publicación desconocido")
    results = {}
    for target in targets:
        name = target["name"]
        if selected is not None and name not in selected:
            results[name] = {"status": "skipped"}
            continue
        try:
            results[name] = publish({**config, **target}, episode, audio, created_at)
        except Exception as exc:
            results[name] = {"status": "failed", "reason": str(exc)}
    statuses = {result["status"] for result in results.values()} - {"skipped", "disabled"}
    status = ("warning" if statuses & {"failed", "staged", "prepared"} else
              "published" if "published" in statuses else "disabled")
    return {"status": status, "targets": results}
