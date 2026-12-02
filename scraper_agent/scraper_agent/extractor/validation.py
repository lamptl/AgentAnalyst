"""Local JSON Schema enforcement for both deterministic and LLM extraction."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple
from jsonschema import SchemaError, validators


def check_output_schema(schema: Dict[str, Any]) -> None:
    """Reject invalid contracts before browser work or provider calls, without dumping schemas."""
    if not isinstance(schema, dict):
        raise ValueError("Invalid output_schema: expected a JSON Schema object.")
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
    try:
        validators.validator_for(schema).check_schema(schema)
    except SchemaError as exc:
        location = ".".join(str(part) for part in exc.path) or "root"
        raise ValueError(f"Invalid output_schema at {location}: violates JSON Schema rule '{exc.validator}'.") from None


def normalize_inferred_schema(value: Any) -> Tuple[Dict[str, Any], List[str]]:
    """Repair a recognized model field-list response; explicit user contracts stay strict."""
    if not isinstance(value, dict):
        raise ValueError("Inferred output_schema must be a JSON Schema object.")
    schema = deepcopy(value)
    warnings: List[str] = []

    def fields_to_object(fields: List[Any]) -> Dict[str, Any]:
        if not fields:
            raise ValueError("Inferred field list is empty.")
        properties, required = {}, []
        for field in fields:
            if not isinstance(field, dict):
                raise ValueError("Inferred field list contains an invalid descriptor.")
            name = field.get("field", field.get("name"))
            if not isinstance(name, str) or not name.strip() or name in properties or "type" not in field:
                raise ValueError("Inferred field descriptors require unique names and JSON Schema types.")
            properties[name] = {
                key: item for key, item in field.items()
                if key not in {"field", "name"} and not (key == "required" and isinstance(item, bool))
            }
            if field.get("required") is True:
                required.append(name)
        result: Dict[str, Any] = {"type": "object", "properties": properties}
        if required:
            result["required"] = required
        return result

    if isinstance(schema.get("items"), list):
        # Common model mistake: {"items": [{"field": "title", "type": "string"}, ...]}.
        record = fields_to_object(schema["items"])
        if schema.get("type") == "array":
            schema["items"] = record
        elif set(schema) <= {"items", "type", "description", "required"}:
            schema = {"type": "object", "properties": {"items": {"type": "array", "items": record}}, "required": ["items"]}
        else:
            raise ValueError("Ambiguous inferred field-list schema.")
        warnings.append("Inferred field descriptors were converted to JSON Schema before extraction.")

    if schema.get("type") == "array":
        # Extraction responses always use the {"items": [...]} envelope.
        definitions = {key: schema[key] for key in ("$schema", "$id", "$defs", "definitions") if key in schema}
        array_schema = {key: item for key, item in schema.items() if key not in definitions}
        schema = {**definitions, "type": "object", "properties": {"items": array_schema}, "required": ["items"]}
        warnings.append("Inferred array schema was wrapped in the extraction items envelope.")

    check_output_schema(schema)
    return schema, warnings


def validate_records(items: List[Dict[str, Any]], schema: Optional[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    if schema is None:
        return items, []
    check_output_schema(schema)
    validator_type = validators.validator_for(schema)
    collection = schema.get("type") == "array"
    items_node = schema.get("properties", {}).get("items", {})
    envelope = isinstance(items_node, dict) and items_node.get("type") == "array"
    item_schema = schema.get("items", {}) if collection else items_node.get("items", {}) if envelope else schema
    if envelope or collection:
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
    result = {"items": accepted} if envelope else accepted
    if (envelope or collection) and accepted and list(validator_type(schema).iter_errors(result)):
        issues.append("Extracted result does not satisfy the output_schema envelope.")
        return [], issues
    return accepted, issues
