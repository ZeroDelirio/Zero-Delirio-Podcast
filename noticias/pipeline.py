"""Flujo diario compartido con el banco de pruebas."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, is_dataclass
import logging
import traceback

from noticias.adapters.feeds import collect, enrich
from noticias.adapters.llm import make_model
from noticias.adapters.markets import make_market_provider
from noticias.adapters.research import GdeltResearch
from noticias.services.market_context import enrich_markets
from noticias.models import utc_now
from noticias.services.editorial import Editorial, shortlist
from noticias.services.progress import Progress
from noticias.services.panel import open_panel
from noticias.services.podcast import generate_podcast
from noticias.services.storage import Store

log = logging.getLogger(__name__)


class WorkflowStopped(Exception):
    """Una etapa necesaria fue omitida en el banco."""


def permitted(controller, key, required=True):
    if controller is None or controller.before(key):
        return True
    if required:
        raise WorkflowStopped(f"Etapa necesaria omitida: {key}")
    return False


def record(controller, key, value):
    if controller:
        controller.after(key, value)


def run(config: dict, store: Store, scheduled_day=None, controller=None) -> int:
    app = config["app"]
    run_id = store.start(config["model"]["name"], scheduled_day)
    progress = None
    try:
        if controller:
            controller.set_run(run_id)
        progress = Progress(store, run_id)
        open_panel(config, run_id)
        permitted(controller, "collect")
        with progress.stage("collect") as metrics:
            feed_stats = []
            pool = collect(config["feeds"], utc_now(), app, stats=feed_stats)
            metrics["feeds"] = feed_stats
            metrics["articles"] = len(pool)
            if not pool:
                metrics["warnings"] = ["No se encontraron noticias recientes"]
        record(controller, "collect", pool)
        snapshots = []
        if permitted(controller, "markets", required=False):
            with progress.stage("markets") as metrics:
                provider = make_market_provider(config["markets"])
                warnings = []
                for index in config["markets"]["indices"]:
                    try:
                        snapshots.append(provider.fetch(index, utc_now()))
                    except Exception as exc:
                        warnings.append(f"{index['symbol']}: {exc}")
                        log.warning("Mercado %s no disponible: %s", index["symbol"], exc)
                if config["markets"].get("enrichment_enabled") and any(
                        "session_date" in market for market in snapshots):
                    try:
                        research = GdeltResearch(config["research_sources"],
                                                 config["podcast"]["research_timeout"],
                                                 config["podcast"]["research_results"])
                        warnings.extend(enrich_markets(snapshots, config["markets"], provider,
                                                        utc_now(), research, make_model(config["model"])))
                    except Exception as exc:
                        warnings.append(f"Contexto bursátil no disponible: {exc}")
                        log.warning("Contexto bursátil no disponible: %s", exc)
                store.save_markets(run_id, snapshots)
                metrics["indices"] = len(snapshots)
                if warnings:
                    metrics["warnings"] = warnings
            record(controller, "markets", snapshots)
        else:
            progress.skip("markets")
        if not pool and not snapshots:
            raise RuntimeError("No hay noticias ni datos de mercado disponibles")
        candidates = shortlist(pool, app["max_candidates"])
        prepared = permitted(controller, "prepare", required=False)
        if prepared:
            with progress.stage("prepare") as metrics:
                with ThreadPoolExecutor(max_workers=app["fetch_workers"]) as executor:
                    futures = [executor.submit(enrich, article, app["fetch_timeout"]) for article in candidates]
                    for index, future in enumerate(as_completed(futures), 1):
                        future.result()
                        if index % 10 == 0:
                            progress.update("prepare", {"processed": index, "total": len(candidates)})
                from collections import Counter
                candidates = [a for a in candidates if a.origin != "discovery_metadata"]
                metrics["candidates_by_publisher"] = dict(Counter(a.publisher for a in candidates))
                metrics["candidates"] = len(candidates)
                metrics["article_extracts"] = sum(a.body_kind == "article_extract" for a in candidates)
            record(controller, "prepare", candidates)
            pool = list({article.id: article for article in pool}.values())
            candidates = list({article.id: article for article in candidates}.values())
        else:
            progress.skip("prepare")

        candidates = [a for a in candidates if a.origin != "discovery_metadata"]
        attempted = {id(article) for article in candidates} if prepared else set()

        def enrich_once(article):
            if id(article) not in attempted:
                attempted.add(id(article))
                enrich(article, app["fetch_timeout"])

        model_config = config["model"]
        rank_options = model_config.get("rank", {})
        rank_model = make_model({**model_config, **rank_options}) if rank_options else None
        editorial = Editorial(make_model(model_config), app["language"], app["max_related"],
                              enrich_once, lookback_hours=app["lookback_hours"],
                              timezone_name=app["timezone"], rank_model=rank_model)
        permitted(controller, "rank")
        with progress.stage("rank") as metrics:
            ranked = editorial.rank(candidates, lambda done, total:
                                    progress.update("rank", {"evaluated": done, "total": total}))
            metrics["recent_candidates"] = len(ranked)
        record(controller, "rank", ranked)
        permitted(controller, "select")
        with progress.stage("select") as metrics:
            market_slot = int(any(abs(m.get("change_pct", 0)) > config["markets"].get("variation_threshold", 1.0)
                              for m in snapshots))
            stories = editorial.build(candidates, pool, max(1, app["max_stories"] - market_slot), app["min_importance"],
                                      config.get("quotas", {}), app["min_quota_importance"],
                                      app["max_per_topic"], ranked=ranked, tiers=config["editorial"],
                                      max_per_publisher=app["max_per_publisher"],
                                      singular_threshold=config.get("podcast", {}).get("singular_threshold", 75))
            if not stories:
                metrics["warnings"] = ["Ninguna noticia cumple los criterios editoriales"]
                if not market_slot:
                    metrics["warnings"].append("Sin movimientos de mercado para locutar. Se omite el episodio")
            metrics["stories"] = len(stories)
            metrics["corroborated"] = sum(s.verification == "corroborated" for s in stories)
        record(controller, "select", stories)
        permitted(controller, "save")
        with progress.stage("save") as metrics:
            store.save(run_id, pool, stories, complete=False)
            metrics["stories"] = len(stories)
        record(controller, "save", store.export(run_id, allow_running=True))
        if not stories and not market_slot:
            log.warning("Informe %s guardado sin material para un episodio", run_id)
            progress.skip_pending()
            store.finish_run(run_id)
            return run_id
        if config["podcast"].get("enabled", True) and permitted(controller, "podcast", required=False):
            with progress.stage("podcast") as metrics:
                episode = generate_podcast(
                    config, store, run_id, allow_running=True,
                    on_progress=lambda phase, done, total: progress.update(
                        "podcast", {"phase": phase, "processed": done, "total": total}))
                metrics["segments"] = len(episode["segments"])
                if episode["warnings"]:
                    metrics["warnings"] = episode["warnings"]
            record(controller, "podcast", episode)
        else:
            progress.skip("podcast")
            progress.skip("audio")
            progress.skip("publish")
            store.finish_run(run_id)
            return run_id
        store.finish_run(run_id)
    except WorkflowStopped as exc:
        if progress:
            progress.skip_pending()
        store.fail(run_id, str(exc))
        return run_id
    except BaseException as exc:
        if progress:
            progress.skip_pending()
            progress.diagnostic("workflow", traceback.format_exc())
        store.fail(run_id, str(exc) or type(exc).__name__)
        raise
    if config.get("audio", {}).get("enabled"):
        from noticias.services.production import produce
        produce(config, store, run_id, controller=controller)
    else:
        progress.skip("audio")
        progress.skip("publish")
    return run_id
