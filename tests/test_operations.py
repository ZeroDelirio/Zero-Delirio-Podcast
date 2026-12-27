from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from noticias.adapters.markets import parse_chart
from noticias.services.progress import Progress, read_status, render_status
from noticias.services.storage import Store


class MarketTests(unittest.TestCase):
    def test_completed_closes_only(self):
        def stamp(day, hour):
            return int(datetime(2026, 12, day, hour, tzinfo=timezone.utc).timestamp())
        payload = {"chart": {"error": None, "result": [{
            "meta": {"exchangeTimezoneName": "UTC", "currency": "USD",
                     "currentTradingPeriod": {"regular": {"start": stamp(19, 9), "end": stamp(19, 17)}}},
            "timestamp": [stamp(17, 9), stamp(18, 9), stamp(19, 9)],
            "indicators": {"quote": [{"close": [100, 110, 150]}]}
        }]}}
        result = parse_chart(payload, {"symbol": "TEST", "name": "Test"},
                             datetime(2026, 12, 19, 12, tzinfo=timezone.utc))
        self.assertEqual(result["session_date"], "2026-12-18")
        self.assertEqual(result["change_pct"], 10)


class ProgressTests(unittest.TestCase):
    def test_live_and_failed_stage(self):
        with TemporaryDirectory() as directory:
            path = str(Path(directory) / "test.sqlite3")
            store = Store(path)
            run_id = store.start("fake")
            progress = Progress(store, run_id)
            with progress.stage("collect") as metrics:
                metrics["articles"] = 20
            with self.assertRaises(ValueError):
                with progress.stage("rank"):
                    progress.update("rank", {"evaluated": 10, "total": 20})
                    live = read_status(path, run_id)
                    self.assertIn("evaluados=10", render_status(live))
                    raise ValueError("fallo")
            progress.skip_pending()
            store.fail(run_id, "fallo")
            result = read_status(path, run_id)
            self.assertEqual(result["stages"][0]["status"], "ok")
            self.assertEqual(result["stages"][3]["status"], "failed")
            self.assertEqual(result["stages"][4]["status"], "skipped")
            store.close()




class PipelineIntegrationTests(unittest.TestCase):
    def test_quiet_day_saves_report_without_publishing_or_resuming(self):
        from unittest.mock import Mock, patch
        from noticias.config import load_config
        from noticias.pipeline import run
        from noticias.services.production import resume_pending

        with TemporaryDirectory() as directory:
            config = load_config("config.toml")
            config["app"]["database"] = str(Path(directory) / "test.sqlite3")
            config["ui"]["auto_open"] = False
            config["audio"]["enabled"] = True
            provider = Mock()
            provider.fetch.side_effect = lambda index, now: {"symbol": index["symbol"], "change_pct": 0.71}
            store = Store(config["app"]["database"])
            try:
                with (
                    patch("noticias.pipeline.collect", return_value=[]),
                    patch("noticias.pipeline.make_market_provider", return_value=provider),
                    patch("noticias.pipeline.generate_podcast") as writer,
                    patch("noticias.services.production.produce") as produce,
                ):
                    run_id = run(config, store)
                    resume_pending(config, store, run_id)
                    writer.assert_not_called()
                    produce.assert_not_called()
                report = store.export(run_id)
                self.assertEqual(len(report["markets"]), 5)
                self.assertEqual(report["stories"], [])
                status = read_status(config["app"]["database"], run_id)
                stages = {s["stage"]: s["status"] for s in status["stages"]}
                self.assertEqual(stages["select"], "warning")
                for stage in ("podcast", "audio", "publish"):
                    self.assertEqual(stages[stage], "skipped")
            finally:
                store.close()

    def test_report_and_podcast_stages_finish(self):
        from unittest.mock import patch, Mock
        from noticias.config import load_config
        from noticias.pipeline import run

        with TemporaryDirectory() as directory:
            config = load_config("config.toml")
            config["app"]["database"] = str(Path(directory) / "test.sqlite3")
            config["ui"]["auto_open"] = False
            config["audio"]["enabled"] = False
            store = Store(config["app"]["database"])
            provider = Mock()
            provider.fetch.side_effect = lambda index, now: {"symbol": index["symbol"], "change_pct": 1.5}
            try:
                with patch("noticias.pipeline.collect", return_value=[]), \
                     patch("noticias.pipeline.make_market_provider", return_value=provider), \
                     patch("noticias.pipeline.make_model", return_value=Mock()), \
                     patch("noticias.pipeline.generate_podcast", return_value={"segments": [1], "warnings": []}):
                    run_id = run(config, store)
                status = read_status(config["app"]["database"], run_id)
                self.assertEqual(status["run"]["status"], "ok")
                self.assertEqual(next(s for s in status["stages"] if s["stage"] == "podcast")["status"], "ok")
                self.assertEqual(len(store.export(run_id)["markets"]), 5)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
