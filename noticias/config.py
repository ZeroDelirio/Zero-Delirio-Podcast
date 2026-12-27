from pathlib import Path
import re
import tomllib
from zoneinfo import ZoneInfo


def load_config(path: str) -> dict:
    file = Path(path).resolve()
    with file.open("rb") as stream:
        config = tomllib.load(stream)
    config["_path"] = str(file)
    app = config["app"]
    app["database"] = str((file.parent / app["database"]).resolve())
    ZoneInfo(app["timezone"])
    for key in ("lookback_hours", "max_articles_per_feed", "max_candidates",
                "max_stories", "max_related", "fetch_timeout", "fetch_workers", "max_per_topic", "max_per_publisher"):
        if not isinstance(app[key], int) or app[key] < 1:
            raise ValueError(f"app.{key} debe ser un entero positivo")
    if type(app.get("min_importance")) is not int or not 0 <= app["min_importance"] <= 100:
        raise ValueError("app.min_importance debe estar entre 0 y 100")
    if type(app.get("min_quota_importance")) is not int or not 0 <= app["min_quota_importance"] <= app["min_importance"]:
        raise ValueError("app.min_quota_importance debe estar entre 0 y min_importance")
    from noticias.services.editorial import TOPICS
    tiers = config["editorial"]
    topics = [topic for tier in ("daily", "medium", "occasional") for topic in tiers[tier]]
    if len(topics) != len(set(topics)) or set(topics) != set(TOPICS):
        raise ValueError("Los niveles editoriales deben cubrir cada tema una sola vez")
    quotas = config.get("quotas", {})
    if any(k not in TOPICS or type(v) is not int or v < 0 for k, v in quotas.items()):
        raise ValueError("Cuotas temáticas inválidas")
    if sum(quotas.values()) > app["max_stories"]:
        raise ValueError("Las cuotas superan el número máximo de noticias")
    markets = config["markets"]
    if not markets["indices"] or len({i["symbol"] for i in markets["indices"]}) != len(markets["indices"]):
        raise ValueError("Los índices de mercado deben tener símbolos únicos")
    podcast = config["podcast"]
    if type(podcast.get("title_history_episodes", 14)) is not int or podcast.get("title_history_episodes", 14) < 1:
        raise ValueError("podcast.title_history_episodes debe ser positivo")
    if type(podcast.get("singular_threshold", 75)) is not int or not 0 <= podcast.get("singular_threshold", 75) <= 100:
        raise ValueError("podcast.singular_threshold debe estar entre 0 y 100")
    for key in ("speakers_file", "output", "characters_file"):
        podcast[key] = str((file.parent / podcast[key]).resolve())
    for key in ("research_results", "research_timeout", "max_lines"):
        if type(podcast[key]) is not int or podcast[key] < 1:
            raise ValueError(f"podcast.{key} debe ser positivo")
    if podcast["max_lines"] < 4:
        raise ValueError("podcast.max_lines debe permitir al menos cuatro intervenciones")
    if type(podcast["max_research_queries"]) is not int or podcast["max_research_queries"] < 0:
        raise ValueError("podcast.max_research_queries debe ser no negativo")
    root = file.parent
    audio = config.get("audio", {"enabled": False})
    config["audio"] = audio
    if audio.get("enabled"):
        if not podcast.get("enabled", True):
            raise ValueError("El audio requiere activar el guion del podcast")
        if not isinstance(audio.get("provider"), str) or not audio["provider"]:
            raise ValueError("audio.provider debe indicar un adaptador")
        for key in ("python", "source", "model", "voices", "output", "ffmpeg"):
            audio[key] = str((root / audio[key]).absolute())
        audio["work"] = str((root / audio.get("work", "data/work")).absolute())
        audio["project_root"] = str(root)
        for key in ("timeout", "pause_turn_ms", "pause_news_ms"):
            if type(audio[key]) is not int or audio[key] <= 0:
                raise ValueError(f"audio.{key} debe ser positivo")
        quality = audio.get("quality", {"enabled": False})
        audio["quality"] = quality
        if quality.get("enabled"):
            for key in ("python", "model"):
                quality[key] = str((root / quality[key]).absolute())
            for key in ("voice_attempts", "turn_attempts"):
                if type(quality[key]) is not int or quality[key] < 1:
                    raise ValueError(f"audio.quality.{key} debe ser positivo")
            if not (0 <= quality["max_wer"] <= 1 and 0 <= quality["min_active"] <= 1
                    and quality["min_rms"] > 0
                    and 0 < quality.get("max_peak", 0.99) <= 1
                    and quality.get("max_silence_sec", 2.5) > 0
                    and 0 < quality["min_words_sec"] < quality["max_words_sec"]):
                raise ValueError("Límites de calidad de audio inválidos")
    publishing = config.get("publishing", {"provider": "disabled"})
    config["publishing"] = publishing
    if publishing["provider"] not in ("disabled", "local", "webdav", "github-pages"):
        raise ValueError("Proveedor de publicación desconocido")
    if publishing["provider"] != "disabled":
        publishing["directory"] = str((root / publishing["directory"]).resolve())
    targets = publishing.get("targets", [])
    names = [target.get("name", "") for target in targets]
    if len(set(names)) != len(names) or any(not re.fullmatch(r"[A-Za-z0-9_-]+", n) for n in names):
        raise ValueError("Los destinos deben tener nombres únicos alfanuméricos")
    for target in targets:
        if target.get("provider", publishing["provider"]) not in ("disabled", "local", "webdav", "github-pages"):
            raise ValueError("Proveedor de destino desconocido")
        base = Path(publishing.get("directory", root / "data/public"))
        target["directory"] = str((root / target.get("directory", base / target["name"])).resolve())
    if not config.get("feeds"):
        raise ValueError("Se necesita al menos una fuente RSS")
    return config
