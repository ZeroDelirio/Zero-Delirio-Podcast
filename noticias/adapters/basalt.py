"""Cliente local de Basalt para respuestas sujetas a un esquema JSON."""
import json
import logging
from urllib.request import Request, urlopen

from noticias.adapters.llm import ModelOutputError, structured_prompt

log = logging.getLogger(__name__)


class BasaltModel:
    def __init__(self, base_url: str, name: str, timeout: int, max_tokens: int,
                 reasoning_budget: int = 0, retry_max_tokens: int | None = None,
                 context: int = 16384):
        self.url = base_url.rstrip("/") + "/v1"
        self.name = name
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.retry_max_tokens = max_tokens if retry_max_tokens is None else retry_max_tokens
        self.context = context
        if not 0 < max_tokens <= self.retry_max_tokens < context:
            raise ValueError("Se requiere 0 < max_tokens <= retry_max_tokens < context")
        if type(reasoning_budget) is not int or not 0 <= reasoning_budget < max_tokens:
            raise ValueError("reasoning_budget debe ser positivo o cero y menor que max_tokens")
        self.reasoning_budget = reasoning_budget

    def _post(self, path: str, **fields) -> dict:
        body = json.dumps({"model": self.name, **fields}).encode()
        request = Request(self.url + path, data=body, headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=self.timeout) as response:
            return json.load(response)

    def release(self):
        self._post("/unload")

    def generate(self, instruction: str, data: dict, schema: dict) -> dict:
        prompt = structured_prompt(instruction, data)
        limit = self.max_tokens
        for attempt in range(2):
            options = {"reasoning_effort": "none"}
            if self.reasoning_budget and not attempt:
                options = {"reasoning_effort": "low", "reasoning_budget_tokens": self.reasoning_budget}
            result = self._post(
                "/chat/completions", messages=[{"role": "user", "content": prompt}],
                stream=False, temperature=0, max_tokens=limit, **options,
                response_format={"type": "json_schema", "json_schema": {
                    "name": "respuesta", "strict": True, "schema": schema}},
            )
            try:
                choice = result["choices"][0]
                if choice.get("finish_reason") == "length":
                    used = (result.get("usage") or {}).get("prompt_tokens")
                    if type(used) is int and 0 <= used < self.context:
                        limit = min(self.retry_max_tokens, self.context - used)
                    raise ValueError("Respuesta truncada")
                parsed = json.loads(choice["message"]["content"])
                if not isinstance(parsed, dict):
                    raise ValueError("Respuesta sin objeto")
                return parsed
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                if attempt:
                    raise ModelOutputError("Respuesta estructurada inválida de Basalt") from exc
                log.warning("Respuesta inválida de Basalt, se reintentará una vez")
