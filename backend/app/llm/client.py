"""LLM client — OpenAI only.

Uses the official `openai` Python SDK. All agents and embeddings run against
OpenAI models (or any OpenAI-compatible endpoint if you point `base_url` at
Azure / OpenRouter / Ollama via `config.yaml` — the wire format is identical).

Config (`config.yaml`) drives model + provider choice per-agent. Secrets come
from env. Clients are cached per `(api_key, base_url)`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from openai import AsyncAzureOpenAI, AsyncOpenAI

from app.config import AgentConfig, AppConfig, ProviderConfig
from app.core.exceptions import ValidationFailed
from app.core.logging import get_logger

log = get_logger(__name__)


@dataclass
class ChatResult:
    content: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None


class LLMClient:
    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._openai_clients: dict[tuple[str, str | None], AsyncOpenAI] = {}
        self._azure_clients: dict[tuple[str, str, str], AsyncAzureOpenAI] = {}

    # ----- chat -----

    async def chat(
        self,
        agent: str,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ChatResult:
        ac = self._agent(agent)
        provider, model = _split_model(ac.model)
        temp = temperature if temperature is not None else ac.temperature
        mx = max_tokens if max_tokens is not None else ac.max_tokens
        client: AsyncOpenAI | AsyncAzureOpenAI = (
            self._azure_client(provider)
            if provider == "azure"
            else self._openai_client(provider)
        )
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temp,
            "max_tokens": mx,
        }
        if tools:
            kwargs["tools"] = tools
        resp = await client.chat.completions.create(**kwargs)
        choice = resp.choices[0]
        content = choice.message.content or ""
        usage = getattr(resp, "usage", None)
        cached = None
        if usage is not None:
            details = getattr(usage, "prompt_tokens_details", None)
            if details is not None:
                cached = getattr(details, "cached_tokens", None)
        return ChatResult(
            content=content,
            model=model,
            prompt_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
            completion_tokens=(
                getattr(usage, "completion_tokens", None) if usage else None
            ),
            cached_tokens=cached,
        )

    # ----- embeddings -----

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        ec = self._config.embeddings
        provider, model = _split_model(ec.model)
        client: AsyncOpenAI | AsyncAzureOpenAI = (
            self._azure_client(provider)
            if provider == "azure"
            else self._openai_client(provider)
        )
        out: list[list[float]] = []
        for i in range(0, len(texts), ec.batch_size):
            batch = texts[i : i + ec.batch_size]
            resp = await client.embeddings.create(model=model, input=batch)
            out.extend(item.embedding for item in resp.data)
        return out

    # ----- internals -----

    def _agent(self, name: str) -> AgentConfig:
        try:
            return self._config.llm.agents[name]
        except KeyError as exc:
            raise ValidationFailed(
                f"No LLM agent config for '{name}'. Add it under llm.agents in config.yaml."
            ) from exc

    def _api_key(self, provider: str) -> str:
        pc = self._provider(provider)
        if not pc.api_key_env:
            raise ValidationFailed(
                f"Provider '{provider}' has no api_key_env set in config.yaml."
            )
        key = os.environ.get(pc.api_key_env, "")
        if not key:
            raise ValidationFailed(
                f"Environment variable {pc.api_key_env} is empty; cannot call {provider}."
            )
        return key

    def _provider(self, name: str) -> ProviderConfig:
        pc = self._config.llm.providers.get(name)
        if pc is None:
            raise ValidationFailed(
                f"No provider config for '{name}'. Add it under llm.providers in config.yaml."
            )
        return pc

    def _openai_client(self, provider: str) -> AsyncOpenAI:
        pc = self._provider(provider)
        api_key = self._api_key(provider)
        base_url = pc.base_url
        if pc.base_url_env:
            env_base = os.environ.get(pc.base_url_env)
            if env_base:
                base_url = env_base
        if provider == "ollama" and base_url and not base_url.rstrip("/").endswith("/v1"):
            base_url = base_url.rstrip("/") + "/v1"
        key = (api_key, base_url)
        client = self._openai_clients.get(key)
        if client is None:
            client = (
                AsyncOpenAI(api_key=api_key, base_url=base_url)
                if base_url
                else AsyncOpenAI(api_key=api_key)
            )
            self._openai_clients[key] = client
        return client

    def _azure_client(self, provider: str) -> AsyncAzureOpenAI:
        pc = self._provider(provider)
        api_key = self._api_key(provider)
        base_url = pc.base_url or ""
        if pc.base_url_env:
            base_url = os.environ.get(pc.base_url_env, base_url)
        if not base_url:
            raise ValidationFailed(
                "Azure provider requires base_url or base_url_env to be set."
            )
        api_version = pc.api_version or "2024-10-21"
        key = (api_key, base_url, api_version)
        client = self._azure_clients.get(key)
        if client is None:
            client = AsyncAzureOpenAI(
                api_key=api_key, azure_endpoint=base_url, api_version=api_version
            )
            self._azure_clients[key] = client
        return client


def _split_model(spec: str) -> tuple[str, str]:
    """'openai/gpt-5' → ('openai', 'gpt-5')."""
    if "/" not in spec:
        raise ValidationFailed(
            f"Model '{spec}' is missing a provider prefix; expected '<provider>/<model>'."
        )
    prefix, rest = spec.split("/", 1)
    return prefix, rest
