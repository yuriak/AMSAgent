"""Small immutable model semantics, separated from runtime transport secrets."""

import json
import math
import os
import re
from dataclasses import dataclass, field
from typing import Literal

from ..preparation import canonical_json, digest_bytes


@dataclass(frozen=True)
class ModelProfile:
    model: str
    provider: str = "openai"
    endpoint_label: str = "default"
    timeout: float = 600
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int = 16384
    seed: int | None = None
    structured_output_mode: Literal["json_schema", "json_object", "prompt_only", "auto"] = (
        "prompt_only"
    )
    # JSON makes nested model-specific configuration immutable and reproducible.
    extra_kwargs_json: str = "{}"

    def __post_init__(self):
        if not self.model or not self.provider or self.timeout <= 0 or self.max_tokens < 1:
            raise ValueError("Invalid model profile")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", self.endpoint_label):
            raise ValueError("Endpoint label must be a non-sensitive name")
        if any(s in self.model + self.provider for s in ("://", "@", "\n")):
            raise ValueError("Model/provider must not contain transport addresses")
        if self.structured_output_mode not in {"auto", "json_schema", "json_object", "prompt_only"}:
            raise ValueError("Unknown structured output mode")
        if type(self.max_tokens) is not int or (
            self.seed is not None and type(self.seed) is not int
        ):
            raise TypeError("Token limit and seed must be integers")
        for value in (self.timeout, self.temperature, self.top_p):
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                raise ValueError("Numeric generation parameters must be finite")
        if self.temperature is not None and self.temperature < 0:
            raise ValueError("Temperature must not be negative")
        if self.top_p is not None and not 0 < self.top_p <= 1:
            raise ValueError("top_p must be in (0, 1]")
        extras = json.loads(self.extra_kwargs_json)
        if not isinstance(extras, dict):
            raise TypeError("Extra model kwargs must be an object")
        forbidden = {
            "api_key",
            "api_base",
            "base_url",
            "headers",
            "extra_headers",
            "authorization",
            "token",
            "password",
            "credentials",
            "api_version",
            "model",
            "messages",
            "tools",
            "tool_choice",
            "response_format",
            "timeout",
            "num_retries",
            "max_retries",
            "drop_params",
            "stream",
            "custom_llm_provider",
            "temperature",
            "top_p",
            "seed",
            "max_tokens",
            "metadata",
            "logger_fn",
            "callbacks",
            "success_callback",
            "failure_callback",
            "client",
            "http_client",
            "async_client",
            "litellm_logging_obj",
            "organization",
            "deployment_id",
            "api_type",
        }

        def inspect(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key.lower() in forbidden or any(
                        x in key.lower()
                        for x in (
                            "secret",
                            "credential",
                            "api_key",
                            "endpoint",
                            "authorization",
                            "password",
                            "access_token",
                            "auth_token",
                            "bearer",
                            "header",
                            "api_base",
                            "base_url",
                            "aws_",
                            "azure_",
                        )
                    ):
                        raise ValueError("Transport/control fields are not model generation kwargs")
                    inspect(item)
            elif isinstance(value, list):
                for item in value:
                    inspect(item)
            elif isinstance(value, str) and "://" in value:
                raise ValueError("Transport URLs are not generation parameters")

        inspect(extras)
        object.__setattr__(self, "extra_kwargs_json", canonical_json(extras))

    def generation_kwargs(self):
        result = json.loads(self.extra_kwargs_json)
        result.update(max_tokens=self.max_tokens)
        for key in ("temperature", "top_p", "seed"):
            value = getattr(self, key)
            if value is not None:
                result[key] = value
        return result

    def safe_config(self):
        return {
            "model": self.model,
            "provider": self.provider,
            "endpoint_label": self.endpoint_label,
            "timeout": self.timeout,
            "structured_output_mode": self.structured_output_mode,
            "generation": self.generation_kwargs(),
        }

    @property
    def identity(self):
        return digest_bytes(canonical_json(self.safe_config()).encode())


@dataclass(frozen=True)
class ModelTransport:
    """Transport secrets stay outside core identity/prompts; applications may persist them."""

    api_base: str | None = field(default=None, repr=False)
    api_key_env: str | None = field(default=None, repr=False)

    api_key: str | None = field(default=None, repr=False)

    def kwargs(self):
        result = {}
        if self.api_base:
            result["api_base"] = self.api_base
        if self.api_key is not None and self.api_key_env:
            raise ValueError("Choose one API credential source")
        if self.api_key is not None:
            result["api_key"] = self.api_key
        if self.api_key_env:
            key = os.environ.get(self.api_key_env)
            if not key:
                raise ValueError("Configured API key environment variable is empty")
            result["api_key"] = key
        return result
