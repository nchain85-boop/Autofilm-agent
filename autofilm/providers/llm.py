"""Text model adapters: OpenAI, Anthropic and Gemini behind one function.

`ask_json(vendor, system, user, model_cls)` returns a validated pydantic object.
Agents call this only when their role is assigned to a real vendor; otherwise
they use their offline engine. Any failure raises ProviderError, and the agent
falls back to the offline engine so a run never dies halfway through.
"""
from __future__ import annotations

import json
import os
import re

import httpx
from pydantic import BaseModel, ValidationError

from ..config import KEY_ENV, MODELS

TIMEOUT = httpx.Timeout(180.0, connect=20.0)


class ProviderError(RuntimeError):
    pass


def _key(vendor: str) -> str:
    k = os.environ.get(KEY_ENV[vendor], "")
    if not k:
        raise ProviderError(f"{KEY_ENV[vendor]} is not set")
    return k


def _openai(system: str, user: str) -> str:
    r = httpx.post("https://api.openai.com/v1/chat/completions", timeout=TIMEOUT,
                   headers={"Authorization": f"Bearer {_key('openai')}"},
                   json={"model": MODELS["openai_text"],
                         "response_format": {"type": "json_object"},
                         "messages": [{"role": "system", "content": system},
                                      {"role": "user", "content": user}]})
    if r.status_code >= 400:
        raise ProviderError(f"openai {r.status_code}: {r.text[:300]}")
    return r.json()["choices"][0]["message"]["content"]


def _anthropic(system: str, user: str) -> str:
    r = httpx.post("https://api.anthropic.com/v1/messages", timeout=TIMEOUT,
                   headers={"x-api-key": _key("anthropic"), "anthropic-version": "2023-06-01"},
                   json={"model": MODELS["anthropic_text"], "max_tokens": 16000,
                         "system": system,
                         "messages": [{"role": "user", "content": user}]})
    if r.status_code >= 400:
        raise ProviderError(f"anthropic {r.status_code}: {r.text[:300]}")
    return "".join(b.get("text", "") for b in r.json()["content"])


def _gemini(system: str, user: str) -> str:
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{MODELS['gemini_text']}:generateContent")
    r = httpx.post(url, timeout=TIMEOUT, headers={"x-goog-api-key": _key("gemini")},
                   json={"systemInstruction": {"parts": [{"text": system}]},
                         "contents": [{"role": "user", "parts": [{"text": user}]}],
                         "generationConfig": {"responseMimeType": "application/json"}})
    if r.status_code >= 400:
        raise ProviderError(f"gemini {r.status_code}: {r.text[:300]}")
    parts = r.json()["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts)


VENDORS = {"openai": _openai, "anthropic": _anthropic, "gemini": _gemini}


def _extract_json(text: str) -> dict:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=0)
    return json.loads(text[start:])


def ask_json(vendor: str, system: str, user: str, model_cls: type[BaseModel],
             retries: int = 1) -> BaseModel:
    if vendor not in VENDORS:
        raise ProviderError(f"unknown text vendor {vendor!r}")
    schema = json.dumps(model_cls.model_json_schema())
    prompt = (f"{user}\n\nReturn ONLY a JSON object that validates against this JSON schema:\n"
              f"{schema}")
    last = None
    for _ in range(retries + 1):
        raw = VENDORS[vendor](system, prompt)
        try:
            return model_cls.model_validate(_extract_json(raw))
        except (ValueError, ValidationError) as e:
            last = e
            prompt = (f"{prompt}\n\nYour previous answer was invalid: {str(e)[:800]}\n"
                      "Fix it and return only the JSON object.")
    raise ProviderError(f"{vendor} returned invalid JSON: {last}")
