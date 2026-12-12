"""Select a structured-output provider for one repository’s workers."""

from functools import partial
from typing import Any, Protocol

from pydantic import BaseModel

from loregraph.config import AnalysisProvider, Settings


class ModelRunner(Protocol):
    async def __call__[T: BaseModel](
        self, prompt: str, output_type: type[T], /
    ) -> T: ...


def configured_runner(settings: Settings) -> ModelRunner:
    if settings.analysis_provider == AnalysisProvider.OPENAI:
        from loregraph.openai_runner import openai_json

        return partial(openai_json, settings=settings)

    from loregraph.codex_runner import codex_json

    return codex_json


def strict_schema(output_type: type[BaseModel]) -> dict[str, Any]:
    schema = output_type.model_json_schema()
    _strict_schema(schema)
    return schema


def _strict_schema(value: Any) -> None:
    """Strict structured output requires every object property to be required."""
    if isinstance(value, dict):
        value.pop("default", None)
        # Strict output requires a bare reference. Keep field descriptions on
        # the enclosing schema so the extractor still sees citation instructions.
        if "$ref" in value and len(value) > 1:
            value["anyOf"] = [{"$ref": value.pop("$ref")}]
        if value.get("type") == "object":
            value["additionalProperties"] = False
            value["required"] = list(value.get("properties", {}))
        for child in value.values():
            _strict_schema(child)
    elif isinstance(value, list):
        for child in value:
            _strict_schema(child)
