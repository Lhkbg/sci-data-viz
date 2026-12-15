"""Small, explicit JSON-contract adapter and validator for the contest runtime."""
from __future__ import annotations

import json
import re

ALIASES = {
    "mainresult": "summary", "result": "summary", "results": "summary", "summary": "summary",
    "figures": "figures", "charts": "figures", "plots": "figures", "figurelist": "figures",
    "artifacts": "artifacts", "outputs": "artifacts", "deliverables": "artifacts",
    "evidence": "reproducibility", "reproducibility": "reproducibility",
    "sources": "sources", "datasources": "data_sources", "status": "status",
    "caseid": "case_id", "uncertainty": "uncertainty", "uncertainties": "uncertainty",
    "errors": "errors", "quality": "quality_checks", "qualitychecks": "quality_checks",
    "statistics": "statistics", "stats": "statistics", "cleaning": "cleaning",
    "captions": "captions", "caption": "captions", "needshumanreview": "needs_human_review",
    "changerecords": "change_records", "changes": "change_records", "methods": "methods",
    "analysisplan": "analysis_plan", "taskunderstanding": "task_understanding",
    "datadictionary": "data_dictionary", "warnings": "warnings",
}


def norm(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def schema_of(case):
    contract = case.get("output_contract")
    if contract is None:
        return None
    if isinstance(contract, dict) and "properties" in contract:
        return contract
    if isinstance(contract, dict):
        return {"type": "object", "properties": contract,
                "required": list(contract), "additionalProperties": False}
    if isinstance(contract, list):
        properties = {}
        for item in contract:
            if isinstance(item, str):
                properties[item] = {}
            elif isinstance(item, dict) and item.get("name"):
                properties[item["name"]] = {key: value for key, value in item.items() if key != "name"}
        return {"type": "object", "properties": properties,
                "required": list(properties), "additionalProperties": False}
    if isinstance(contract, str):
        names = [token for token in re.split(r"[,\s]+", contract.strip()) if token]
        return {"type": "object", "properties": {name: {} for name in names},
                "required": names, "additionalProperties": False}
    return None


def rich_value(name, rich):
    normalized = norm(name)
    source = ALIASES.get(normalized)
    if source and source in rich:
        return rich[source]
    for key, value in rich.items():
        if norm(key) == normalized:
            return value
    return None


def _default(schema):
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        return {}
    if kind == "array":
        return []
    return None


def _adapt(value, schema, name, rich, gaps):
    if value is None:
        gaps.append(f"unmapped contract field: {name}")
        return _default(schema)
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        if not isinstance(value, dict):
            # A missing rich object is still built from its nested aliases when possible.
            value = {}
        return _build_object(value, schema, rich, gaps, prefix=name + ".", allow_root=False)
    if kind == "array":
        if not isinstance(value, list):
            gaps.append(f"type mismatch at {name}: expected array")
            return []
        if "items" in schema:
            return [_adapt(item, schema["items"], f"{name}[{index}]", rich, gaps)
                    for index, item in enumerate(value)]
        return value
    if kind == "string" and not isinstance(value, str):
        if isinstance(value, (int, float, bool)):
            return str(value)
        gaps.append(f"type mismatch at {name}: expected string")
        return json.dumps(value, ensure_ascii=False)
    if kind == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
        gaps.append(f"type mismatch at {name}: expected integer")
    if kind == "number" and (not isinstance(value, (int, float)) or isinstance(value, bool)):
        gaps.append(f"type mismatch at {name}: expected number")
    if kind == "boolean" and not isinstance(value, bool):
        gaps.append(f"type mismatch at {name}: expected boolean")
    if "enum" in schema and value not in schema["enum"]:
        gaps.append(f"value outside enum at {name}: {value!r}")
    return value


def _build_object(source, schema, rich, gaps, prefix="", allow_root=False):
    properties = schema.get("properties", {})
    mapped = {}
    for name, child_schema in properties.items():
        if isinstance(source, dict) and name in source:
            value = source[name]
        elif allow_root:
            value = rich_value(name, rich)
        else:
            value = None
        mapped[name] = _adapt(value, child_schema or {}, prefix + name, rich, gaps)
    if schema.get("additionalProperties") is not False and isinstance(source, dict):
        for key, value in source.items():
            if key not in mapped:
                mapped[key] = value
    return mapped


def build_result(rich, case):
    schema = schema_of(case)
    if schema is None:
        return rich, []
    gaps = []
    mapped = _build_object(rich, schema, rich, gaps, allow_root=True)
    # The runtime requires case_id in addition to the original output contract.
    mapped["case_id"] = rich["case_id"]
    if "status" in schema.get("properties", {}):
        mapped["status"] = rich["status"]
    return mapped, gaps


def _type_ok(value, kind):
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    if kind == "string":
        return isinstance(value, str)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "null":
        return value is None
    return True


def _validate_value(value, schema, path, problems):
    if not schema:
        return
    if "type" in schema and not _type_ok(value, schema["type"]):
        problems.append(f"type mismatch at {path}: expected {schema['type']}, got {type(value).__name__}")
        return
    if "enum" in schema and value not in schema["enum"]:
        problems.append(f"value outside enum at {path}: {value!r}")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        # Contest runtime requires every declared output_contract field, not only JSON Schema required[].
        for name in properties:
            if name not in value:
                problems.append(f"contract field missing: {path}.{name}" if path else f"contract field missing: {name}")
        for name in schema.get("required", []):
            if name not in value:
                problem = f"required field missing: {path}.{name}" if path else f"required field missing: {name}"
                if problem not in problems:
                    problems.append(problem)
        for name, child in properties.items():
            if name in value:
                _validate_value(value[name], child or {}, f"{path}.{name}" if path else name, problems)
        if schema.get("additionalProperties") is False:
            for name in value:
                if name not in properties and name != "case_id":
                    problems.append(f"additionalProperties:false but extra field present: {path}.{name}" if path else
                                    f"additionalProperties:false but extra field present: {name}")
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            _validate_value(item, schema["items"], f"{path}[{index}]", problems)


def validate_contract(result, case):
    schema = schema_of(case)
    problems = []
    if schema is None:
        for name in ("case_id", "status"):
            if name not in result:
                problems.append(f"default field missing: {name}")
        if "status" in result and result["status"] not in ("success", "partial", "failed"):
            problems.append("status must be success/partial/failed when no contract is supplied")
        return problems
    _validate_value(result, schema, "", problems)
    if "case_id" not in result:
        problems.append("case_id missing")
    return problems
