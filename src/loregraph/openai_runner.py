"""Request structured output directly from the OpenAI Responses API."""

import asyncio

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI
from pydantic import BaseModel, ValidationError

from loregraph.config import Settings
from loregraph.errors import ProviderError
from loregraph.model_runner import strict_schema

_TIMEOUT_SECONDS = 120


def _request_error(exc: APIStatusError) -> ProviderError:
    if exc.code == "invalid_json_schema":
        return ProviderError(
            "OpenAI rejected LoreGraph’s output schema. Check the worker version "
            "and the model’s structured-output support."
        )
    messages = {
        401: "OpenAI authentication failed. Check LOREGRAPH_OPENAI_API_KEY on the worker.",
        403: "OpenAI denied access. Check the project key’s permissions for the configured model.",
        404: "OpenAI could not find the requested resource. Check LOREGRAPH_OPENAI_MODEL and model access.",
        408: "The OpenAI request timed out. Check connectivity and retry the saved job.",
        429: "OpenAI reached a rate or usage limit. Check the project’s limits and available credit before retrying.",
    }
    if exc.status_code >= 500:
        return ProviderError(
            "The OpenAI service failed. Check its availability and retry the saved job."
        )
    return ProviderError(
        messages.get(
            exc.status_code,
            f"OpenAI rejected the request (HTTP {exc.status_code}). Check the configured model and its structured-output support.",
        )
    )


async def openai_json[T: BaseModel](
    prompt: str, output_type: type[T], *, settings: Settings
) -> T:
    key = settings.openai_api_key
    if key is None:
        raise ProviderError("Set LOREGRAPH_OPENAI_API_KEY on the worker.")
    try:
        # The queue owns retries. Bound the entire request inside the job lease.
        async with (
            asyncio.timeout(_TIMEOUT_SECONDS),
            AsyncOpenAI(
                api_key=key.get_secret_value(), max_retries=0, timeout=_TIMEOUT_SECONDS
            ) as client,
        ):
            response = await client.responses.create(
                model=settings.openai_model,
                input=prompt,
                store=False,
                text={
                    "format": {
                        "type": "json_schema",
                        "name": output_type.__name__,
                        "strict": True,
                        "schema": strict_schema(output_type),
                    }
                },
            )
    except (TimeoutError, APITimeoutError):
        raise ProviderError(
            "The OpenAI request timed out. Check availability and retry the saved job."
        ) from None
    except APIConnectionError:
        raise ProviderError(
            "The worker could not reach OpenAI. Check its network connection and retry."
        ) from None
    except APIStatusError as exc:
        raise _request_error(exc) from None
    if (
        response.incomplete_details
        and response.incomplete_details.reason == "max_output_tokens"
    ):
        raise ProviderError(
            "OpenAI reached the model’s output limit. Inspect the saved job and check the configured model."
        )
    if response.status != "completed":
        raise ProviderError(
            "OpenAI did not complete the result. Check service availability and inspect the saved job before retrying."
        )
    if any(
        part.type == "refusal"
        for item in response.output
        if item.type == "message"
        for part in item.content
    ):
        raise ProviderError(
            "OpenAI declined the request. Inspect the saved job and review its evidence manually."
        )
    try:
        return output_type.model_validate_json(response.output_text)
    except ValidationError:
        raise ProviderError(
            "The OpenAI result did not match LoreGraph’s expected JSON. Check model compatibility before retrying."
        ) from None
