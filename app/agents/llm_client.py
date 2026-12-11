"""Cliente de Google Gemini (SDK google-genai) con reintentos y selección
automática de modelo cuando el configurado ya no está disponible (404)."""
from __future__ import annotations

import json
import re
import time

FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-flash-lite-latest", "gemini-flash-latest"]


class LLMUnavailable(RuntimeError):
    pass


class GeminiClient:
    def __init__(self, api_key: str, model: str):
        if not api_key:
            raise LLMUnavailable("GEMINI_API_KEY no está configurada (variable de entorno o archivo .env).")
        from google import genai
        self._client = genai.Client(api_key=api_key)
        self.model = model
        self._tried: set[str] = set()

    def _next_model(self, error_text: str) -> str | None:
        """Ante un 404 usa el modelo que Google sugiere en el mensaje o uno de respaldo."""
        self._tried.add(self.model)
        suggested = re.findall(r"models/([\w.\-]+)", error_text)
        for cand in [m for m in suggested if m != self.model] + FALLBACK_MODELS:
            if cand not in self._tried:
                return cand
        return None

    def generate(self, prompt: str, system: str | None = None, temperature: float = 0.1,
                 retries: int = 4) -> str:
        from google.genai import types
        cfg = types.GenerateContentConfig(system_instruction=system, temperature=temperature)
        last: Exception | None = None
        attempt = 0
        while attempt < retries:
            try:
                resp = self._client.models.generate_content(model=self.model, contents=prompt, config=cfg)
                return (resp.text or "").strip()
            except Exception as exc:  # noqa: BLE001
                last = exc
                text = str(exc)
                if "404" in text or "NOT_FOUND" in text:
                    nxt = self._next_model(text)
                    if nxt is None:
                        break
                    self.model = nxt          # cambio de modelo: no cuenta como reintento
                    continue
                if "API_KEY_INVALID" in text or "PERMISSION_DENIED" in text or "401" in text:
                    break                     # error de credenciales: no tiene sentido reintentar
                attempt += 1
                time.sleep(min(2 ** attempt * 2, 20))   # 429 / 503 transitorios
        raise LLMUnavailable(f"Gemini no respondió (modelo {self.model}): {last}")

    def generate_json(self, prompt: str, system: str | None = None) -> dict | list:
        text = self.generate(prompt, system=system)
        m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
        raw = m.group(1) if m else text
        start = min([i for i in (raw.find("{"), raw.find("[")) if i >= 0], default=0)
        return json.loads(raw[start:])
