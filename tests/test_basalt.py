import json
import unittest
from unittest.mock import patch

from noticias.adapters.llm import ModelOutputError, make_model
from noticias.services.editorial import RANK_SCHEMA


class BasaltTests(unittest.TestCase):
    def setUp(self):
        self.model = make_model(dict(provider="basalt", name="gemma", timeout=30,
                                     base_url="http://127.0.0.1:18080/", max_tokens=500))

    @patch("noticias.adapters.basalt.urlopen")
    def test_schema_and_release(self, send):
        reply = {"choices": [{"message": {"content": '{"importance":60}'}, "finish_reason": "stop"}]}
        send.return_value.__enter__.return_value.read.side_effect = [json.dumps(reply), "{}"]
        data = {"title": "noticia"}
        self.assertEqual(self.model.generate("Evalúa", data, RANK_SCHEMA), {"importance": 60})
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:18080/v1/chat/completions")
        body = json.loads(request.data)
        self.assertEqual(body["response_format"]["json_schema"]["schema"], RANK_SCHEMA)
        self.assertEqual(body["reasoning_effort"], "none")
        self.assertEqual(body["max_tokens"], 500)
        self.assertIn("no fiables", body["messages"][0]["content"])
        self.model.release()
        request = send.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/v1/unload"))
        self.assertEqual(json.loads(request.data), {"model": "gemma"})

    def test_invalid_or_truncated_response(self):
        with patch.object(self.model, "_post", side_effect=[
            {"choices": [{"message": {"content": "[]"}}]},
            {"choices": [{"message": {"content": "{}"}, "finish_reason": "length"}]},
        ]) as send:
            with self.assertRaises(ModelOutputError):
                self.model.generate("Evalúa", {}, RANK_SCHEMA)
            self.assertEqual(send.call_count, 2)

    def test_budget_and_retry_without_reasoning(self):
        model = make_model(dict(provider="basalt", name="qwen4", timeout=30,
                                base_url="http://localhost", max_tokens=4096, reasoning_budget=1536))
        with patch.object(model, "_post", side_effect=[
            {"choices": [{"message": {"content": "{}"}, "finish_reason": "length"}]},
            {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]},
        ]) as send:
            model.generate("Evalúa", {}, RANK_SCHEMA)
            first, retry = send.call_args_list
            self.assertEqual(first.kwargs["reasoning_effort"], "low")
            self.assertEqual(first.kwargs["reasoning_budget_tokens"], 1536)
            self.assertEqual(retry.kwargs["reasoning_effort"], "none")
            self.assertNotIn("reasoning_budget_tokens", retry.kwargs)

    def test_no_room_for_answer(self):
        with self.assertRaises(ValueError):
            make_model(dict(provider="basalt", name="qwen4", timeout=30,
                            base_url="http://localhost", max_tokens=512, reasoning_budget=512))

    def test_truncation_retry_respects_remaining_context(self):
        model = make_model(dict(provider="basalt", name="qwen4", timeout=30,
                                base_url="http://localhost", max_tokens=2048,
                                retry_max_tokens=4096, context=16384))
        for used, expected in ((6474, 4096), (13000, 3384)):
            with self.subTest(used=used), patch.object(model, "_post", side_effect=[
                {"choices": [{"message": {"content": "{"}, "finish_reason": "length"}],
                 "usage": {"prompt_tokens": used}},
                {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]},
            ]) as send:
                self.assertEqual(model.generate("Contrasta", {}, RANK_SCHEMA), {})
                self.assertEqual([call.kwargs["max_tokens"] for call in send.call_args_list],
                                 [2048, expected])
