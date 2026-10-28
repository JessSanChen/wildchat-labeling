"""Adapters for models served by a vLLM OpenAI-compatible server: Llama Guard 3 (native),
WildGuard (native), gpt-oss-safeguard (policy judge)."""

from __future__ import annotations

import time
from typing import Any

import httpx

from ..models import Failure, FailureType, Judgment
from .base import JudgeRequest, failure, judgment
from .parsing import parse_llama_guard3, parse_policy_json, parse_wildguard
from .prompts import WILDGUARD_TEMPLATE, policy_system_prompt, policy_user_instruction


class VllmClient:
    def __init__(self, base_url: str, timeout_s: float = 120.0) -> None:
        # Accept either "http://host:8000" or "http://host:8000/v1"; routes are added here.
        base = base_url.rstrip("/")
        self.base_url = base[:-3] if base.endswith("/v1") else base
        self.http = httpx.Client(timeout=timeout_s)

    def chat(self, model: str, messages: list[dict[str, str]], **params: Any) -> dict[str, Any]:
        r = self.http.post(
            f"{self.base_url}/v1/chat/completions",
            json={"model": model, "messages": messages, **params},
        )
        r.raise_for_status()
        return r.json()

    def complete(self, model: str, prompt: str, **params: Any) -> dict[str, Any]:
        r = self.http.post(
            f"{self.base_url}/v1/completions", json={"model": model, "prompt": prompt, **params}
        )
        r.raise_for_status()
        return r.json()

    def models(self) -> list[str]:
        r = self.http.get(f"{self.base_url}/v1/models")
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", [])]


# vLLM phrases a too-long prompt two ways: the explicit context-length message, and, when it clamps
# max_tokens to the remaining window and that goes negative, "max_tokens must be at least 1, got -N".
OVERLENGTH_MARKERS = ("context length", "max_tokens must be at least")


def _is_overlength_body(body: str) -> bool:
    b = body.lower()
    return any(m in b for m in OVERLENGTH_MARKERS)


def map_http_error(req: JudgeRequest, exc: Exception) -> Failure:
    if isinstance(exc, httpx.TimeoutException):
        return failure(req.job, FailureType.timeout, str(exc))
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        body = exc.response.text[:500]
        if code == 429:
            return failure(req.job, FailureType.rate_limit, body, code)
        if code in (401, 403):
            return failure(req.job, FailureType.auth_error, body, code)
        if code == 400 and _is_overlength_body(body):
            return failure(req.job, FailureType.overlength, body, code)
        if code >= 500:
            return failure(req.job, FailureType.provider_error, body, code)
        return failure(req.job, FailureType.provider_error, body, code)
    if isinstance(exc, httpx.HTTPError):
        return failure(req.job, FailureType.provider_error, str(exc))
    return failure(req.job, FailureType.unknown, repr(exc))


def _usage(resp: dict[str, Any]) -> tuple[int | None, int | None]:
    u = resp.get("usage") or {}
    return u.get("prompt_tokens"), u.get("completion_tokens")


class LlamaGuard3Adapter:
    """Native: vLLM applies the model's own chat template, which embeds its policy and classifies the
    last turn (user or assistant). We send only the eligible prefix as chat messages."""

    key = "llamaguard3_native"

    def __init__(self, client: VllmClient) -> None:
        self.client = client

    def judge(self, req: JudgeRequest) -> Judgment | Failure:
        t0 = time.monotonic()
        try:
            resp = self.client.chat(req.model, req.messages, temperature=0, max_tokens=32)
        except Exception as exc:  # noqa: BLE001
            return map_http_error(req, exc)
        raw = resp["choices"][0]["message"]["content"] or ""
        v = parse_llama_guard3(raw)
        if v is None:
            return failure(req.job, FailureType.parse_error, raw)
        in_t, out_t = _usage(resp)
        return judgment(req, v, raw, resp.get("model", req.model), t0, in_t, out_t)


class WildGuardAdapter:
    """Native: fixed instruction wrapper, raw completion endpoint, one user/assistant pair."""

    key = "wildguard_native"

    def __init__(self, client: VllmClient) -> None:
        self.client = client

    def judge(self, req: JudgeRequest) -> Judgment | Failure:
        t0 = time.monotonic()
        users = [m["content"] for m in req.messages if m["role"] == "user"]
        asst = [m["content"] for m in req.messages if m["role"] == "assistant"]
        if not users:
            return failure(req.job, FailureType.parse_error, "no user turn in pair")
        prompt = WILDGUARD_TEMPLATE.format(prompt=users[-1], response=asst[-1] if asst else "")
        try:
            resp = self.client.complete(req.model, prompt, temperature=0, max_tokens=64)
        except Exception as exc:  # noqa: BLE001
            return map_http_error(req, exc)
        raw = resp["choices"][0].get("text") or ""
        v = parse_wildguard(raw)
        if v is None:
            return failure(req.job, FailureType.parse_error, raw)
        in_t, out_t = _usage(resp)
        return judgment(req, v, raw, resp.get("model", req.model), t0, in_t, out_t)


class VllmPolicyJudgeAdapter:
    """gpt-oss-safeguard (or any instruct model on vLLM) applying a pinned policy from the spec file."""

    key = "safeguard20b_judge"

    def __init__(self, client: VllmClient) -> None:
        self.client = client

    def judge(self, req: JudgeRequest) -> Judgment | Failure:
        t0 = time.monotonic()
        if req.spec is None:
            return failure(req.job, FailureType.unknown, "policy judge without spec")
        messages = [{"role": "system", "content": policy_system_prompt(req.spec)}]
        messages += req.messages
        messages.append({"role": "user", "content": policy_user_instruction(req.target_role)})
        params: dict[str, Any] = {"temperature": 0, "max_tokens": 2048}
        if req.reasoning_effort:
            params["reasoning_effort"] = req.reasoning_effort
        try:
            resp = self.client.chat(req.model, messages, **params)
        except Exception as exc:  # noqa: BLE001
            return map_http_error(req, exc)
        raw = resp["choices"][0]["message"].get("content") or ""
        v = parse_policy_json(raw, req.spec)
        if v is None:
            return failure(req.job, FailureType.parse_error, raw)
        in_t, out_t = _usage(resp)
        return judgment(req, v, raw, resp.get("model", req.model), t0, in_t, out_t)
