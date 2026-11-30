from typing import Any

from pydantic import BaseModel

# Keywords strict structured-output modes reject or ignore; Pydantic re-validates the result anyway.
_UNSUPPORTED_KEYS = {"default", "title", "examples", "minLength", "maxLength"}
_NAME_MAPS = {"properties", "$defs"}


def _normalize(node: Any) -> Any:
    if isinstance(node, list):
        return [_normalize(item) for item in node]
    if not isinstance(node, dict):
        return node
    result: dict[str, Any] = {}
    for key, value in node.items():
        if key in _UNSUPPORTED_KEYS:
            continue
        if key in _NAME_MAPS:
            # Keys here are field names, which may legitimately be called "title" or "default".
            result[key] = {name: _normalize(sub) for name, sub in value.items()}
        else:
            result[key] = _normalize(value)
    if "properties" in result:
        result["required"] = list(result["properties"])
        result["additionalProperties"] = False
    return result


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    return _normalize(model.model_json_schema())
