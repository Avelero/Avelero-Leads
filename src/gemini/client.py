"""GeminiClient -- thin wrapper around the google-genai SDK.

Public surface:
    - class ``GeminiClient`` with ``__init__(config, rate_limiter=None)``
    - ``GeminiClient.generate(prompt, user_message, model=None,
      json_mode=False, temperature=0.1, grounding=False) -> dict``
      returning ``{"text": str, "input_tokens": int, "output_tokens": int,
      "served_model": str}``
    - ``GeminiClient.generate_batch(prompt, items, model=None,
      json_mode=True) -> dict`` returning
      ``{"results": list, "input_tokens": int, "output_tokens": int}``

Uses a single API key (``config.gemini_api_key``). The optional
``rate_limiter`` (a sliding-window limiter keyed by model name) is awaited
before every call when provided.

When ``grounding=True``, Google Search grounding is attached as a tool.
The ``prompt`` argument is forwarded as the SDK's ``system_instruction``;
``user_message`` is the actual content sent to the model.
"""

from __future__ import annotations

import json
from typing import Any

from google import genai
from google.genai import types

from src.utils.logger import get_logger


logger = get_logger(__name__)


def is_gemini_3(served_model: str) -> bool:
    """Return ``True`` if ``served_model`` belongs to the Gemini 3 family."""
    return bool(served_model) and served_model.lower().startswith("gemini-3")


class GeminiClient:
    """Single-key Gemini client backed by the google-genai SDK."""

    def __init__(self, config, rate_limiter=None) -> None:
        self._config = config
        self._rate_limiter = rate_limiter
        self._client = genai.Client(api_key=config.gemini_api_key)

    def _resolve_model(self, model: str | None) -> str:
        if model:
            return model
        return getattr(self._config, "model_enrichment", "gemini-2.5-flash-lite")

    def _build_config(
        self,
        *,
        system_instruction: str | None,
        json_mode: bool,
        temperature: float,
        grounding: bool,
    ) -> Any:
        kwargs: dict[str, Any] = {"temperature": temperature}
        if system_instruction:
            kwargs["system_instruction"] = system_instruction
        if json_mode:
            kwargs["response_mime_type"] = "application/json"
        if grounding:
            kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
        return types.GenerateContentConfig(**kwargs)

    async def generate(
        self,
        prompt: str,
        user_message: str,
        model: str = None,
        json_mode: bool = False,
        temperature: float = 0.1,
        grounding: bool = False,
        max_retries: int | None = None,
    ) -> dict:
        """Run a single Gemini call.

        Returns:
            ``{"text": str, "input_tokens": int, "output_tokens": int,
            "served_model": str}``.
        """
        del max_retries  # SDK handles transient retries internally.

        resolved_model = self._resolve_model(model)
        system_instruction = (prompt or "").strip() or None
        content = (user_message or "").strip() or (prompt or "")

        gen_config = self._build_config(
            system_instruction=system_instruction,
            json_mode=json_mode,
            temperature=temperature,
            grounding=grounding,
        )

        if self._rate_limiter is not None:
            await self._rate_limiter.acquire(resolved_model)

        try:
            response = await self._client.aio.models.generate_content(
                model=resolved_model,
                contents=content,
                config=gen_config,
            )
        except Exception:
            logger.error("Gemini call failed (model=%s)", resolved_model)
            raise

        usage = getattr(response, "usage_metadata", None)
        input_tokens = getattr(usage, "prompt_token_count", 0) or 0
        output_tokens = getattr(usage, "candidates_token_count", 0) or 0
        served_model = getattr(response, "model_version", "") or resolved_model

        return {
            "text": response.text or "",
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "served_model": served_model,
        }

    async def generate_batch(
        self,
        prompt: str,
        items: list[str],
        model: str = None,
        json_mode: bool = True,
    ) -> dict:
        """Combine items into a single Gemini call and parse the JSON array.

        Returns:
            ``{"results": list, "input_tokens": int, "output_tokens": int}``
        """
        if not items:
            return {"results": [], "input_tokens": 0, "output_tokens": 0}

        parts = [f"--- Item {idx} ---\n{item}" for idx, item in enumerate(items, start=1)]
        combined = "\n\n".join(parts)
        batch_instruction = (
            f"{prompt}\n\n"
            "Process each item listed below and return a JSON array where each "
            "element corresponds to one item in the same order."
        )

        result = await self.generate(
            prompt=batch_instruction,
            user_message=combined,
            model=model,
            json_mode=json_mode,
        )

        text = result["text"].strip()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            logger.error(
                "Failed to parse batch JSON response: %s | raw=%r",
                exc, text[:500],
            )
            raise

        return {
            "results": parsed,
            "input_tokens": result["input_tokens"],
            "output_tokens": result["output_tokens"],
        }
