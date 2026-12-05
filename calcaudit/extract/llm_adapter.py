from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class LLMAdapter(ABC):
    """Interface for LLM backends.

    Principle 1: 'LLMs read, code decides.' Models may only do extraction,
    entity normalisation, and plain-language explanation. They never decide
    that something is an error and never do arithmetic.
    """

    @property
    @abstractmethod
    def is_configured(self) -> bool:
        """Whether a live model backend is configured and ready."""

    @abstractmethod
    def extract_structured(self, text: str, schema_hint: dict[str, Any]) -> dict[str, Any]:
        """Extract structured key-value fields from text."""

    @abstractmethod
    def normalize_entity_name(self, candidate: str, choices: list[str]) -> str | None:
        """Optional tie-breaker for fuzzy entity resolution."""

    @abstractmethod
    def explain_finding(self, template_text: str, context: dict[str, Any]) -> str:
        """Produce a plain-language explanation from a deterministic finding."""


class LocalStubLLMAdapter(LLMAdapter):
    """Offline-by-default local stub implementation.

    Makes zero external API calls. Uses deterministic fallback behaviour.
    """

    @property
    def is_configured(self) -> bool:
        return False

    def extract_structured(self, text: str, schema_hint: dict[str, Any]) -> dict[str, Any]:
        return {}

    def normalize_entity_name(self, candidate: str, choices: list[str]) -> str | None:
        return None

    def explain_finding(self, template_text: str, context: dict[str, Any]) -> str:
        return template_text


class CloudLLMAdapter(LLMAdapter):
    """Optional cloud LLM adapter, disabled by default unless explicitly configured."""

    def __init__(self, endpoint: str | None = None, api_key: str | None = None) -> None:
        self._endpoint = endpoint
        self._api_key = api_key

    @property
    def is_configured(self) -> bool:
        return bool(self._endpoint and self._api_key)

    def extract_structured(self, text: str, schema_hint: dict[str, Any]) -> dict[str, Any]:
        if not self.is_configured:
            raise RuntimeError("CloudLLMAdapter is disabled: no endpoint/api_key configured.")
        raise NotImplementedError("CloudLLMAdapter HTTP client is not enabled in offline mode.")

    def normalize_entity_name(self, candidate: str, choices: list[str]) -> str | None:
        if not self.is_configured:
            return None
        raise NotImplementedError("CloudLLMAdapter HTTP client is not enabled in offline mode.")

    def explain_finding(self, template_text: str, context: dict[str, Any]) -> str:
        return template_text
