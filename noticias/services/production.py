"""Coordina síntesis y publicación con puntos de reanudación persistentes."""
import json
from pathlib import Path
import shutil
import traceback

from noticias.adapters.audio import build_job, digest, render_episode
from noticias.adapters.llm import make_model
from noticias.adapters.ming_worker import atomic_json
from noticias.adapters.publishing import publish_targets
from noticias.services.podcast import load_speakers
from noticias.services.progress import Progress
from noticias.services.episode_format import format_episode
from noticias.services.episode_notes import build_notes, finalize_episode


def restore_editorial_stages(store, run_id, episode):
    with store.db:
        # Los informes anteriores pueden tener un guion terminado sin el hito correspondiente.
        store.db.execute("UPDATE run_stages SET status='ok',finished_at=?,details=? "
                         "WHERE run_id=? AND stage='podcast' AND status='pending'",
                         (episode["created_at"], json.dumps({"segments": len(episode["segments"])}), run_id))
        store.db.execute("UPDATE run_stages SET status='skipped' WHERE run_id=? "
                         "AND stage NOT IN ('podcast','audio','publish') AND status='pending'", (run_id,))


def read_audio_manifest(path):
    if not path.exists():
        return None
    audio = json.loads(path.read_text(encoding="utf-8"))
    return audio if all(Path(audio[k]).is_file() for k in ("master", "mp3")) else None


def compact_state(store, run_id, episode):
    state = store.production_state(run_id, episode["episode_id"])
    audio = state.get("audio")
    if audio and (not Path(audio["mp3"]).is_file() or not Path(audio["notes"]).is_file()
                  or not Path(audio["dialogue"]).is_file()):
        state.pop("audio", None)
    return state


def produce(config, store, run_id, controller=None):
    try:
        return _produce(config, store, run_id, controller)
    except Exception:
        progress = Progress.resume(store, run_id)
        failed = store.db.execute("SELECT stage FROM run_stages WHERE run_id=? AND status='failed' "
                                  "ORDER BY position DESC LIMIT 1", (run_id,)).fetchone()
        progress.diagnostic(failed["stage"] if failed else "production", traceback.format_exc())
        raise


def _produce(config, store, run_id, controller=None):
    audio_config = config.get("audio", {})
    if not audio_config.get("enabled"):
        return None
    report = store.export(run_id)
    episode = report.get("podcast")
    if not episode or not episode.get("segments"):
        raise ValueError("No hay un guion terminado para producir")
    if episode.get("schema_version", 0) < 3:
        format_episode(episode, report, timezone=config.get("app", {}).get("timezone", "Europe/Madrid"),
                       program=config.get("podcast", {}).get("program_name", "Zero Delirio"))
    directory = Path(audio_config["output"]) / f"run-{run_id}-episode-{episode['episode_id']}"
    directory.mkdir(parents=True, exist_ok=True)
    compact = audio_config.get("compact_outputs", False) and not (directory / "audio.json").exists()
    work = (Path(audio_config["work"]) / directory.name) if compact else directory
    if compact:
        if work.is_symlink() or work.resolve().is_relative_to(directory.resolve()) or directory.resolve().is_relative_to(work.resolve()):
            raise ValueError("El trabajo temporal debe estar separado de los entregables")
    state = compact_state(store, run_id, episode) if compact else {}
    progress = Progress.resume(store, run_id)
    restore_editorial_stages(store, run_id, episode)
    manifest_path = directory / "audio.json"
    audio = state.get("audio") if compact else read_audio_manifest(manifest_path)
    if controller and not controller.before("audio"):
        progress.skip("audio")
        progress.skip("publish")
        return {"status": "skipped"}
    if compact:
        marker = work / ".zero-delirio-work"
        if work.exists() and not marker.exists():
            raise ValueError(f"El directorio temporal no pertenece a Zero Delirio · {work}")
        if marker.exists() and marker.read_text(encoding="utf-8") != f"{run_id}:{episode['episode_id']}":
            raise ValueError(f"El directorio temporal pertenece a otra ejecución · {work}")
        work.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"{run_id}:{episode['episode_id']}", encoding="utf-8")
    if audio_config.get("provider") == "ming":
        speakers = load_speakers(config["podcast"]["speakers_file"])
        expected = digest(build_job(episode, speakers, audio_config, work.resolve()))
        if audio and (audio.get("format_version") != 3 or audio.get("job_sha256") != expected):
            audio = None
    if not audio:
        with progress.stage("audio") as details:
            release = audio_config.get("release_model", audio_config.get("release_ollama", True))
            if config["model"]["provider"] in ("ollama", "basalt") and release:
                make_model(config["model"]).release()
            speakers = load_speakers(config["podcast"]["speakers_file"])
            def update(value):
                progress.update("audio", {"processed": value["done"], "total": value["total"]})
            audio = render_episode(episode, speakers, audio_config, work, update)
            details["turns"] = len(audio["lines"])
    else:
        with store.db:
            store.db.execute("UPDATE run_stages SET status='ok',details=? WHERE run_id=? "
                             "AND stage='audio' AND status!='ok'",
                             (json.dumps({"turns": len(audio["lines"])}), run_id))
    audio = finalize_episode(directory, episode, report, audio, keep_master=not compact)
    if compact:
        dialogue = directory / (audio["episode_title"] + ".json")
        atomic_json(dialogue, episode)
        audio["dialogue"] = str(dialogue.resolve())
        state["audio"] = audio
        state.pop("publication", None)
        store.save_production_state(run_id, episode["episode_id"], state)
        if work.exists():
            shutil.rmtree(work)
    else:
        atomic_json(manifest_path, audio)
        atomic_json(directory / "episode.json", episode)
    if config.get("_skip_publish", False):
        progress.skip("publish")
        return {"status": "skipped"}
    if controller:
        controller.after("audio", audio)
        if not controller.before("publish"):
            progress.skip("publish")
            return {"status": "skipped"}
    with progress.stage("publish") as details:
        result = publish_targets(config["publishing"], episode, audio, episode["created_at"],
                                 controller.targets if controller else None)
        publication = {**result, "config_sha256": digest(config["publishing"])}
        if compact:
            state["publication"] = publication
            store.save_production_state(run_id, episode["episode_id"], state)
        else:
            atomic_json(directory / "publication.json", publication)
        details["publication"] = result["status"]
        if result["status"] in ("staged", "prepared", "warning"):
            details["warnings"] = [result.get("reason", "Hay destinos pendientes o con errores")]
            if result["status"] == "warning":
                details["publication_result"] = result
    if controller:
        controller.after("publish", result)
    return result


def resume_pending(config, store, run_id):
    report = store.export(run_id)
    episode = report.get("podcast")
    if not episode:
        skipped = store.db.execute(
            "SELECT 1 FROM run_stages WHERE run_id=? AND stage='podcast' AND status='skipped'",
            (run_id,)).fetchone()
        if skipped:
            return None
        return produce(config, store, run_id)
    Progress.resume(store, run_id)
    restore_editorial_stages(store, run_id, episode)
    directory = Path(config["audio"]["output"]) / f"run-{run_id}-episode-{episode['episode_id']}"
    compact = config["audio"].get("compact_outputs", False) and not (directory / "audio.json").exists()
    if compact:
        state = compact_state(store, run_id, episode)
        audio = state.get("audio")
        if audio:
            work = Path(config["audio"]["work"]) / directory.name
            speakers = load_speakers(config["podcast"]["speakers_file"])
            if audio.get("job_sha256") != digest(build_job(episode, speakers, config["audio"], work.resolve())):
                audio = None
            elif Path(audio["notes"]).read_text(encoding="utf-8") != build_notes(episode, report):
                audio = None
        publication = state.get("publication", {})
        if audio and publication.get("config_sha256") == digest(config["publishing"]) and publication.get(
                "status") in ("published", "prepared", "staged", "disabled"):
            return publication
        return produce(config, store, run_id)
    record = directory / "publication.json"
    if record.exists():
        state = json.loads(record.read_text(encoding="utf-8"))
        audio = read_audio_manifest(directory / "audio.json")
        if config["audio"].get("provider") == "ming" and audio:
            speakers = load_speakers(config["podcast"]["speakers_file"])
            expected = digest(build_job(episode, speakers, config["audio"], directory.resolve()))
            if audio.get("job_sha256") != expected:
                audio = None
        if audio and episode.get("schema_version") == 3:
            notes = Path(audio.get("notes", ""))
            if not notes.is_file() or notes.read_text(encoding="utf-8") != build_notes(episode, report):
                return produce(config, store, run_id)
        if (state.get("config_sha256") == digest(config["publishing"]) and audio
                and (config["audio"].get("provider") != "ming" or audio.get("format_version") == 3)
                and state.get("status") in ("published", "prepared", "staged", "disabled")):
            return state
    return produce(config, store, run_id)
