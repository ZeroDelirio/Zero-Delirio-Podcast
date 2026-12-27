import argparse
import json
import logging
from pathlib import Path
import sys
import time

from noticias.config import load_config
from noticias.pipeline import run
from noticias.scheduler import serve, daily
from noticias.services.storage import Store
from noticias.services.progress import (read_status, render_status, read_podcast_status,
                                       render_podcast_status)
from noticias.services.podcast import generate_podcast, write_json_atomic


def main():
    parser = argparse.ArgumentParser(description="Zero Delirio · Informativo con IA local")
    parser.add_argument("--no-panel", action="store_true", help="No abrir una terminal gráfica")
    parser.add_argument("--config", default="config.toml", help="Archivo TOML de configuración")
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="Recopilar y procesar ahora")
    run_parser.add_argument("--no-publish", action="store_true", help="Generar el episodio sin publicar")
    commands.add_parser("daily", help="Ejecutar una vez por fecha local")
    commands.add_parser("schedule", help="Ejecutar diariamente a las 06:00")
    export = commands.add_parser("export", help="Exportar resultados a JSON")
    export.add_argument("--run-id", type=int)
    export.add_argument("--output", help="Archivo de destino; por defecto, salida estándar")
    status = commands.add_parser("status", help="Consultar hitos y tiempos")
    status.add_argument("--run-id", type=int)
    status.add_argument("--until-done", action="store_true", help=argparse.SUPPRESS)
    status.add_argument("--hold", action="store_true", help=argparse.SUPPRESS)
    status.add_argument("--watch", action="store_true", help="Actualizar el panel cada dos segundos")
    podcast = commands.add_parser("podcast", help="Generar un guion desde un informe guardado")
    podcast.add_argument("--run-id", type=int)
    podcast.add_argument("--resume-episode", type=int, help="Reintentar segmentos de respaldo de un guion")
    podcast.add_argument("--brief-story", action="append", default=[], metavar="ID",
                         help="Condensar una noticia concreta en una mención breve")
    podcast.add_argument("--output", help="Copia adicional del guion JSON")
    podcast_status = commands.add_parser("podcast-status", help="Consultar progreso del guion")
    podcast_status.add_argument("--episode-id", type=int)
    podcast_status.add_argument("--watch", action="store_true")
    podcast_status.add_argument("--until-done", action="store_true", help=argparse.SUPPRESS)
    podcast_status.add_argument("--hold", action="store_true", help=argparse.SUPPRESS)
    commands.add_parser("init", help="Crear la base de datos")
    panel = commands.add_parser("voice-panel", help="Abrir el panel local de voces")
    panel.add_argument("--port", type=int, default=8765)
    panel.add_argument("--no-browser", action="store_true")
    bank = commands.add_parser("test-bank", help="Abrir el banco de pruebas de Zero Delirio")
    bank.add_argument("--port", type=int, default=8766)
    bank.add_argument("--no-browser", action="store_true")
    production = commands.add_parser("produce", help="Reanudar audio y publicación de un informe")
    production.add_argument("--run-id", type=int, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("trafilatura").setLevel(logging.ERROR)
    try:
        config = load_config(args.config)
        if args.no_panel:
            config["ui"]["auto_open"] = False
        if args.command == "run":
            config["_skip_publish"] = args.no_publish
        if args.command == "podcast-status":
            while True:
                data = read_podcast_status(config["app"]["database"], args.episode_id)
                if args.watch and sys.stdout.isatty():
                    print("\033[2J\033[H", end="")
                print(render_podcast_status(data), flush=True)
                if not args.watch or (args.until_done and data["status"] != "running"):
                    if args.hold and sys.stdin.isatty():
                        input("Pulsa Intro para cerrar el panel.")
                    break
                time.sleep(2)
            return
        if args.command == "status":
            while True:
                data = read_status(config["app"]["database"], args.run_id)
                if args.watch and sys.stdout.isatty():
                    print("\033[2J\033[H", end="")
                print(render_status(data), flush=True)
                done = data["run"]["status"] != "running" and not any(
                    s["status"] in ("pending", "running") for s in data["stages"])
                if not args.watch or (args.until_done and done):
                    if args.hold and sys.stdin.isatty():
                        input("Pulsa Intro para cerrar el panel.")
                    break
                time.sleep(2)
            return
        if args.command == "schedule":
            serve(config)
            return
        if args.command == "voice-panel":
            from noticias.services.voice_panel import serve as serve_voice_panel
            serve_voice_panel(config, args.port, not args.no_browser)
            return
        if args.command == "test-bank":
            from noticias.services.test_bank import serve as serve_test_bank
            serve_test_bank(config, args.port, not args.no_browser)
            return
        if args.command == "daily":
            print(f"Ejecución diaria: {daily(config)}")
            return
        store = Store(config["app"]["database"])
        try:
            if args.command == "produce":
                from noticias.services.production import resume_pending
                print(resume_pending(config, store, args.run_id))
            elif args.command == "podcast":
                episode = generate_podcast(config, store, args.run_id, open_window=True,
                                           resume_episode_id=args.resume_episode,
                                           brief_story_ids=args.brief_story)
                if args.output:
                    write_json_atomic(args.output, episode)
                print(f"Guion completado: {episode['episode_id']}")
            elif args.command == "run":
                print(f"Ejecución completada: {run(config, store)}")
            elif args.command == "init":
                print(config["app"]["database"])
            else:
                data = json.dumps(store.export(args.run_id), ensure_ascii=False, indent=2)
                if args.output:
                    Path(args.output).write_text(data + "\n", encoding="utf-8")
                else:
                    print(data)
        finally:
            store.close()
    except KeyboardInterrupt:
        print("Interrumpido", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        logging.error("%s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
