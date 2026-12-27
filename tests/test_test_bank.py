from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
from io import BytesIO
import xml.etree.ElementTree as ET
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from noticias.adapters.feeds import parse_feed
from noticias.adapters.publishing import merge_remote_feed, publish_targets
from noticias.models import Article, Story, utc_now
from noticias.services.editorial import Editorial, Evaluation
from noticias.services.episode_format import choose_title
from noticias.services.test_bank import BankController, isolated_config
from noticias.services.storage import Store
from noticias.config import load_config
from noticias.pipeline import run


def article(identifier):
    return Article(identifier, "https://example.org/" + identifier, identifier, "Texto",
                   "feed_excerpt", "Medio", "Medio", "2026-03-19T10:00:00+00:00",
                   "2026-03-19T11:00:00+00:00")


class BankTests(unittest.TestCase):
    def test_gate_and_skip(self):
        with TemporaryDirectory() as tmp:
            bank = BankController(Path(tmp) / "session", [{"name": "principal"}])
            result = []
            thread = threading.Thread(target=lambda: result.append(bank.before("collect")))
            thread.start()
            for _ in range(100):
                if bank.state["status"] == "waiting":
                    break
                time.sleep(.01)
            bank.decide("skip", [])
            thread.join(2)
            self.assertEqual(result, [False])
            self.assertEqual(bank.state["stages"]["collect"]["status"], "skipped")

    def test_config_isolation(self):
        with TemporaryDirectory() as tmp:
            config = {"app": {"database": "/production/db"}, "ui": {"auto_open": True},
                      "podcast": {"output": "/production/podcast"},
                      "audio": {"enabled": False},
                      "publishing": {"provider": "local", "directory": "/production/public",
                                     "targets": [{"name": "uno", "provider": "webdav"}]}}
            local = isolated_config(config, tmp)
            self.assertTrue(local["app"]["database"].startswith(tmp))
            self.assertFalse(local["ui"]["auto_open"])
            self.assertEqual(config["app"]["database"], "/production/db")
            self.assertTrue(local["publishing"]["targets"][0]["directory"].startswith(tmp))

    def test_targets_are_independent(self):
        config = {"provider": "local", "targets": [{"name": "uno"}, {"name": "dos"}, {"name": "tres"}]}
        def fake_publish(target, *args):
            if target["name"] == "uno":
                raise ValueError("fallo")
            return {"status": "published"}
        with patch("noticias.adapters.publishing.publish", side_effect=fake_publish) as call:
            result = publish_targets(config, {}, {}, "", ["uno", "dos"])
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result["targets"]["uno"]["status"], "failed")
        self.assertEqual(result["targets"]["dos"]["status"], "published")
        self.assertEqual(result["targets"]["tres"]["status"], "skipped")

    def test_remote_feed_keeps_existing_episodes(self):
        old = b"<rss><channel><title>Programa</title><item><guid>old</guid></item></channel></rss>"
        new = b"<rss><channel><item><guid>new</guid></item></channel></rss>"
        with patch("noticias.adapters.publishing.urlopen", return_value=BytesIO(old)):
            merged = merge_remote_feed({"public_base_url": "https://example.org"}, new)
        self.assertEqual([x.text for x in ET.fromstring(merged).findall("./channel/item/guid")],
                         ["new", "old"])

    def test_reuters_discovery_checks_source(self):
        xml = b"""<rss><channel><item><title>Hallazgo - Reuters</title>
        <link>https://news.google.com/rss/articles/one</link>
        <pubDate>Thu, 19 Mar 2026 10:00:00 GMT</pubDate>
        <source url="https://www.reuters.com">Reuters</source></item>
        <item><title>Otro - Blog</title><link>https://news.google.com/rss/articles/two</link>
        <pubDate>Thu, 19 Mar 2026 10:00:00 GMT</pubDate>
        <source url="https://notreuters.com">Blog</source></item></channel></rss>"""
        feed = {"name": "Reuters vía Google News", "publisher": "Reuters", "discovery_source": "reuters.com"}
        result = parse_feed(xml, feed, utc_now(), 10)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].title, "Hallazgo")
        self.assertEqual(result[0].origin, "discovery_metadata")

    def test_singular_story_can_enter_below_importance_floor(self):
        a, b = article("a"), article("b")
        ranked = [Evaluation(a, 90, "", "economy", "new_event", "", "", 10),
                  Evaluation(b, 20, "", "science", "new_event", "", "", 95)]
        editorial = Editorial(None, "es", 1)
        def verify(e, pool):
            return SimpleNamespace(article=e.article, topic=e.topic, same_event_ids=[e.article.id])
        with patch.object(editorial, "verify", side_effect=verify):
            result = editorial.build([a, b], [a, b], 2, 55, {}, ranked=ranked)
        self.assertEqual({s.article.id for s in result}, {"a", "b"})

    def test_title_rejects_repeated_wording(self):
        model = SimpleNamespace(generate=lambda *args: {"title": "Hallazgo lunar"})
        result = choose_title(model, [{"title": "Nuevo océano en Europa"}], ["Hallazgo lunar"])
        self.assertEqual(result, "Nuevo océano en Europa")

    def test_guided_pipeline_skips_optional_stages(self):
        with TemporaryDirectory() as tmp:
            config = load_config("config.toml")
            config["audio"]["enabled"] = False
            config["app"]["database"] = str(Path(tmp) / "db.sqlite")
            config["ui"]["auto_open"] = False
            a = article("a")
            story = Story(a, 80, "Motivo", "Hecho.", None, "single_source", "Una fuente")
            results = {}
            controller = SimpleNamespace(
                set_run=lambda run_id: None,
                before=lambda stage: stage not in ("markets", "prepare"),
                after=lambda stage, value: results.update({stage: value}))
            store = Store(config["app"]["database"])
            try:
                with patch("noticias.pipeline.collect", return_value=[a]), \
                     patch("noticias.pipeline.make_model"), \
                     patch("noticias.pipeline.Editorial") as editorial, \
                     patch("noticias.pipeline.generate_podcast", return_value={"segments": [1], "warnings": []}):
                    editorial.return_value.rank.return_value = []
                    editorial.return_value.build.return_value = [story]
                    run_id = run(config, store, controller=controller)
                self.assertIn("save", results)
                self.assertNotIn("markets", results)
                self.assertEqual(store.export(run_id)["stories"][0]["id"], "a")
            finally:
                store.close()
