"""Embedding and rerank client abstractions with bounded retry handling.

Concrete clients speak OpenAI-compatible ``/embeddings`` and Cohere-compatible
``/rerank`` HTTP APIs (AvalAI by default).  Tests inject deterministic mock
objects satisfying the ``EmbeddingClient`` / ``RerankClient`` protocols.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import httpx

from app.core.config import Settings, get_settings

DEFAULT_MAX_RETRIES = 3
DEFAULT_BACKOFF_BASE_SECONDS = 0.5
MAX_BACKOFF_SECONDS = 8.0


class RAGClientError(Exception):
    """Base error for embedding/rerank client failures."""


class EmbeddingClientError(RAGClientError):
    pass


class RerankClientError(RAGClientError):
    pass


@dataclass(frozen=True)
class RerankResult:
    index: int
    relevance_score: float


@runtime_checkable
class EmbeddingClient(Protocol):
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one embedding vector per input text, in input order."""
        ...


@runtime_checkable
class RerankClient(Protocol):
    def rerank(
        self,
        query: str,
        documents: Sequence[str],
        top_n: int | None = None,
    ) -> list[RerankResult]:
        """Return rerank results referencing indices into ``documents``."""
        ...


class _RetryingHttpClient:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout: float,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE_SECONDS,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._timeout = timeout
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._transport = transport
        self._sleep = sleep

    def _retry_delay(self, attempt: int, retry_after: str | None) -> float:
        delay = min(self._backoff_base * (2**attempt), MAX_BACKOFF_SECONDS)
        if retry_after is not None:
            try:
                requested = float(retry_after)
            except ValueError:
                requested = None
            if requested is not None and requested >= 0:
                delay = min(requested, MAX_BACKOFF_SECONDS * 2)
        return delay

    def _post_json(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        error_cls: type[RAGClientError],
        label: str,
    ) -> Any:
        url = f"{self._base_url.rstrip('/')}{path}"
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        attempts = self._max_retries + 1
        last_error = "unknown error"
        for attempt in range(attempts):
            try:
                with httpx.Client(
                    timeout=self._timeout, transport=self._transport
                ) as client:
                    response = client.post(url, json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                last_error = f"timeout after {self._timeout}s ({type(exc).__name__})"
                if attempt + 1 >= attempts:
                    break
                self._sleep(self._retry_delay(attempt, None))
                continue
            except httpx.HTTPError as exc:
                last_error = f"transport error ({type(exc).__name__}: {exc})"
                if attempt + 1 >= attempts:
                    break
                self._sleep(self._retry_delay(attempt, None))
                continue

            if response.status_code == 429 or response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                if attempt + 1 >= attempts:
                    break
                self._sleep(
                    self._retry_delay(attempt, response.headers.get("Retry-After"))
                )
                continue
            if response.status_code >= 400:
                raise error_cls(
                    f"{label} request failed with HTTP {response.status_code}: "
                    f"{response.text[:300]}"
                )
            try:
                return response.json()
            except ValueError as exc:
                raise error_cls(f"{label} response was not valid JSON") from exc

        raise error_cls(
            f"{label} request failed after {attempts} attempt(s): {last_error}"
        )


class OpenAICompatibleEmbeddingClient(_RetryingHttpClient):
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        dimensions: int,
        timeout: float = 15.0,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE_SECONDS,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            backoff_base=backoff_base,
            transport=transport,
            sleep=sleep,
        )
        self._model = model
        self._dimensions = dimensions

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        items = list(texts)
        if not items:
            return []
        payload = {
            "model": self._model,
            "input": items,
            "dimensions": self._dimensions,
        }
        data = self._post_json(
            "/embeddings",
            payload,
            error_cls=EmbeddingClientError,
            label="Embedding",
        )
        entries = data.get("data") if isinstance(data, dict) else None
        if not isinstance(entries, list) or len(entries) != len(items):
            returned = len(entries) if isinstance(entries, list) else "no"
            raise EmbeddingClientError(
                f"Embedding response returned {returned} vectors for {len(items)} inputs"
            )
        try:
            ordered = sorted(
                entries,
                key=lambda entry: int(entry.get("index", 0))
                if isinstance(entry, dict)
                else 0,
            )
        except (TypeError, ValueError) as exc:
            raise EmbeddingClientError("Malformed embedding response entries") from exc

        vectors: list[list[float]] = []
        for entry in ordered:
            embedding = entry.get("embedding") if isinstance(entry, dict) else None
            if not isinstance(embedding, list) or len(embedding) != self._dimensions:
                actual = len(embedding) if isinstance(embedding, list) else "unknown"
                raise EmbeddingClientError(
                    f"Embedding dimension mismatch: expected {self._dimensions}, "
                    f"got {actual}"
                )
            try:
                vectors.append([float(value) for value in embedding])
            except (TypeError, ValueError) as exc:
                raise EmbeddingClientError("Embedding contains non-numeric values") from exc
        return vectors


class CohereCompatibleRerankClient(_RetryingHttpClient):
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout: float = 10.0,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE_SECONDS,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            backoff_base=backoff_base,
            transport=transport,
            sleep=sleep,
        )
        self._model = model

    def rerank(
        self,
        query: str,
        documents: Sequence[str],
        top_n: int | None = None,
    ) -> list[RerankResult]:
        docs = list(documents)
        if not docs:
            return []
        payload: dict[str, Any] = {
            "model": self._model,
            "query": query,
            "documents": docs,
        }
        if top_n is not None:
            payload["top_n"] = top_n
        data = self._post_json(
            "/rerank",
            payload,
            error_cls=RerankClientError,
            label="Rerank",
        )
        entries = data.get("results") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise RerankClientError("Rerank response is missing a 'results' list")

        results: list[RerankResult] = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise RerankClientError("Malformed rerank result entry")
            raw_index = entry.get("index")
            raw_score = entry.get("relevance_score", entry.get("score"))
            if raw_index is None or raw_score is None:
                raise RerankClientError(
                    "Rerank result entry is missing index or relevance_score"
                )
            try:
                results.append(
                    RerankResult(index=int(raw_index), relevance_score=float(raw_score))
                )
            except (TypeError, ValueError) as exc:
                raise RerankClientError(
                    "Rerank result contains invalid index or score"
                ) from exc
        return results


def build_embedding_client(settings: Settings | None = None) -> OpenAICompatibleEmbeddingClient:
    cfg = settings or get_settings()
    return OpenAICompatibleEmbeddingClient(
        api_key=cfg.resolved_openai_api_key,
        base_url=cfg.resolved_openai_base_url,
        model=cfg.openai_embedding_model,
        dimensions=cfg.embedding_dimensions,
        timeout=cfg.embedding_timeout_seconds,
    )


def build_rerank_client(settings: Settings | None = None) -> CohereCompatibleRerankClient | None:
    cfg = settings or get_settings()
    if not cfg.resolved_rerank_api_key and not cfg.rerank_base_url:
        return None
    return CohereCompatibleRerankClient(
        api_key=cfg.resolved_rerank_api_key,
        base_url=cfg.resolved_rerank_base_url,
        model=cfg.rerank_model,
        timeout=cfg.rerank_timeout_seconds,
    )
