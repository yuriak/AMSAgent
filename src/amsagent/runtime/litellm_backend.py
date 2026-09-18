"""Independent chat calls over the existing task request contracts."""

import time
from dataclasses import replace

import litellm

from ..engines.base import BackendOutputError, BackendRequestError, BackendUnavailable, Usage
from ..engines.llm import PreliminaryAssessment, PreliminaryRequest, TaskResponse
from ..engines.relevance import RelevanceOutput, RelevanceRequest
from .profile import ModelTransport


def normalize_error(exc):
    """Return only stable, safe error codes; never retain provider payloads."""
    e = litellm.exceptions
    permanent = (
        (e.AuthenticationError, "authentication"),
        (e.PermissionDeniedError, "permission"),
        (e.ContextWindowExceededError, "context_window"),
        (e.UnsupportedParamsError, "unsupported_parameters"),
        (e.NotFoundError, "model_not_found"),
        (e.BadRequestError, "invalid_request"),
    )
    for kind, code in permanent:
        if isinstance(exc, kind):
            return BackendRequestError(code)
    if isinstance(exc, (e.Timeout, e.APIConnectionError, e.RateLimitError)):
        return BackendUnavailable("transient_provider_failure")
    if getattr(exc, "status_code", None) in {500, 502, 503, 504}:
        return BackendUnavailable("temporary_service_failure")
    return BackendRequestError("provider_failure")


def resolve_profile(profile):
    if profile.structured_output_mode != "auto":
        return profile
    # Resolve from local capability metadata once, before creating an Analysis Run.
    schema = litellm.supports_response_schema(
        model=profile.model, custom_llm_provider=profile.provider
    )
    params = (
        litellm.get_supported_openai_params(
            model=profile.model, custom_llm_provider=profile.provider
        )
        or []
    )
    mode = (
        "json_schema" if schema else "json_object" if "response_format" in params else "prompt_only"
    )
    return replace(profile, structured_output_mode=mode)


def messages_for(request):
    if isinstance(request, RelevanceRequest):
        return [
            {"role": "system", "content": request.instructions},
            {"role": "user", "content": request.payload_json},
        ]
    text = "## Patient Context\n" + request.context_markdown
    if getattr(request, "retrieved_knowledge", None):
        knowledge = request.retrieved_knowledge
        if knowledge.startswith("# Retrieved Clinical Knowledge\n"):
            knowledge = knowledge.split("\n", 1)[1].lstrip("\n")
        text += "\n\n## Retrieved Clinical Knowledge\n" + knowledge
    text += "\n\n## Current Clinical Question\n" + request.task.question
    if request.task.considerations:
        text += "\n\n## Considerations\n" + request.task.considerations
    if getattr(request, "preliminary_assessment", None):
        text += "\n\n## Preliminary Assessment\n" + request.preliminary_assessment
    if not isinstance(request, PreliminaryRequest):
        text += "\n\n## Final Synthesis\nProvide the final answer to the current clinical question."
    return [{"role": "system", "content": request.instructions}, {"role": "user", "content": text}]


class LiteLLMTaskBackend:
    def __init__(self, profile, transport=None):
        self.profile = resolve_profile(profile)
        self.transport = transport or ModelTransport()

    @property
    def identity(self):
        return "litellm-task/2:" + self.profile.identity

    async def complete(self, request):
        kwargs = self.profile.generation_kwargs()
        if isinstance(request, (PreliminaryRequest, RelevanceRequest)):
            mode = self.profile.structured_output_mode
            if mode == "json_schema":
                kwargs["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "relevance"
                        if isinstance(request, RelevanceRequest)
                        else "clinical_assessment",
                        "strict": True,
                        "schema": (
                            RelevanceOutput
                            if isinstance(request, RelevanceRequest)
                            else PreliminaryAssessment
                        ).model_json_schema(),
                    },
                }
            elif mode == "json_object":
                kwargs["response_format"] = {"type": "json_object"}
        start = time.monotonic()
        try:
            response = await litellm.acompletion(
                model=self.profile.model,
                custom_llm_provider=self.profile.provider,
                messages=messages_for(request),
                timeout=self.profile.timeout,
                num_retries=0,
                drop_params=False,
                **kwargs,
                **self.transport.kwargs(),
            )
        except Exception as exc:  # noqa: BLE001 -- provider boundary strips unsafe payloads
            raise normalize_error(exc) from None
        choice = response.choices[0] if response.choices else None
        content = choice.message.content if choice else None
        usage = getattr(response, "usage", None)
        telemetry = {
            "elapsed_seconds": time.monotonic() - start,
            "finish_reason": choice.finish_reason if choice else None,
            "model_profile": self.profile.safe_config(),
            "usage": {
                "input_tokens": getattr(usage, "prompt_tokens", None),
                "output_tokens": getattr(usage, "completion_tokens", None),
            },
            "reasoning_content": getattr(choice.message, "reasoning_content", None)
            if choice
            else None,
        }
        code = None
        if telemetry["finish_reason"] == "length":
            code = "output_truncated"
        elif not isinstance(content, str) or not content.strip():
            code = "missing_assistant_content"
        if code:
            telemetry.update(
                error_code=code, partial_content=content if isinstance(content, str) else None
            )
            raise BackendOutputError(code, telemetry)
        return TaskResponse(
            content,
            Usage(getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None)),
            telemetry,
        )
