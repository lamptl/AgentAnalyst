"""Local JSON Schema enforcement for both deterministic and LLM extraction."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
from jsonschema import validators


def validate_records(items: List[Dict[str, Any]], schema: Optional[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    if not schema:
        return items, []
    validator_type = validators.validator_for(schema)
    validator_type.check_schema(schema)

    def check_refs(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"$ref", "$dynamicRef", "$recursiveRef"} and not str(item).startswith("#"):
                    raise ValueError("External schema references are not supported.")
                check_refs(item)
        elif isinstance(value, list):
            for item in value:
                check_refs(item)

    check_refs(schema)  # Validation must never fetch network or filesystem references.
    envelope = isinstance(schema.get("properties", {}).get("items"), dict)
    item_schema = schema["properties"]["items"].get("items", {}) if envelope else schema
    if envelope:
        validator = validator_type(schema).evolve(schema=item_schema)
    else:
        validator = validator_type(item_schema)
    accepted, issues = [], []
    for index, item in enumerate(items, 1):
        errors = list(validator.iter_errors(item))
        if errors:
            locations = sorted({".".join(str(p) for p in error.absolute_path) or "record" for error in errors})
            issues.append(f"Record {index} rejected by output_schema at {', '.join(locations)}.")
        else:
            accepted.append(item)
    if envelope and accepted and list(validator_type(schema).iter_errors({"items": accepted})):
        issues.append("Extracted result does not satisfy the output_schema envelope.")
        return [], issues
    return accepted, issues
