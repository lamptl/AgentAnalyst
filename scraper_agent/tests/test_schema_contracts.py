"""Regressions for model-generated schemas; all provider responses are synthetic."""
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from scraper_agent.config.settings import Settings
from scraper_agent.extractor.llm_extractor import LLMExtractor
from scraper_agent.extractor.validation import check_output_schema, normalize_inferred_schema, validate_records


FIELDS = [
    {'field': 'title', 'type': 'string', 'description': 'Tiêu đề'},
    {'field': 'url', 'type': 'string', 'description': 'Đường dẫn chi tiết'},
    {'field': 'published_date', 'type': 'string', 'format': 'date', 'description': 'Ngày đăng'},
    {'field': 'content', 'type': 'string', 'description': 'Nội dung chi tiết'},
]


def test_reported_field_list_is_normalized_without_mutating_the_response():
    raw = {'items': deepcopy(FIELDS)}
    schema, warnings = normalize_inferred_schema(raw)
    assert raw == {'items': FIELDS}
    fields = schema['properties']['items']['items']['properties']
    assert fields['published_date'] == {'type': 'string', 'format': 'date', 'description': 'Ngày đăng'}
    assert fields['title']['type'] == 'string'
    assert warnings and 'converted' in warnings[0]
    records, issues = validate_records([{'title': 'Crash issue'}, {'title': 123}], schema)
    assert records == [{'title': 'Crash issue'}]
    assert len(issues) == 1


def test_required_fields_and_nested_constraints_survive_field_list_conversion():
    schema, _ = normalize_inferred_schema({'items': [
        {'name': 'title', 'type': 'string', 'required': True},
        {'name': 'details', 'type': 'object', 'required': ['count'], 'properties': {'count': {'type': 'integer'}}},
    ]})
    good = {'title': 'Crash', 'details': {'count': 2}}
    accepted, issues = validate_records([good, {'details': {'count': 2}}, {'title': 'Crash', 'details': {}}], schema)
    assert accepted == [good]
    assert len(issues) == 2


@pytest.mark.parametrize('invalid', [
    {'items': [{'title': 'Example data, not a schema'}]},
    {'items': [{'field': 'title', 'type': 'not-a-type'}]},
    {'items': [{'field': 'title', 'type': 'string'}, {'field': 'title', 'type': 'number'}]},
    {'items': []},
    ['not', 'a', 'schema'],
])
def test_unrecognized_model_schemas_are_rejected_concisely(invalid):
    with pytest.raises(ValueError) as error:
        normalize_inferred_schema(invalid)
    assert len(str(error.value)) < 250
    assert 'metaschema' not in str(error.value)


def test_user_schema_is_never_reinterpreted_as_a_field_list():
    with pytest.raises(ValueError, match='Invalid output_schema at items') as error:
        validate_records([{'title': 'Crash'}], {'items': FIELDS})
    assert len(str(error.value)) < 250
    assert 'Tiêu đề' not in str(error.value)


def test_inferred_array_keeps_local_definitions_and_collection_constraints():
    raw = {'type': 'array', 'minItems': 2, '$defs': {'record': {
        'type': 'object', 'properties': {'title': {'type': 'string'}}, 'required': ['title'],
    }}, 'items': {'$ref': '#/$defs/record'}}
    schema, warnings = normalize_inferred_schema(raw)
    good = [{'title': 'Crash A'}, {'title': 'Crash B'}]
    assert validate_records(good, schema) == (good, [])
    assert validate_records(good[:1], schema)[0] == []
    assert warnings


def test_explicit_array_schema_validates_records_and_collection_constraints():
    schema = {'type': 'array', 'minItems': 2, 'items': {'type': 'object', 'required': ['name']}}
    records = [{'name': 'A'}, {'name': 'B'}]
    assert validate_records(records, schema) == (records, [])
    assert validate_records(records[:1], schema)[0] == []


def test_record_field_named_items_is_not_mistaken_for_an_extraction_envelope():
    schema = {'type': 'object', 'required': ['items'], 'properties': {'items': {'type': 'integer'}}}
    assert validate_records([{'items': 2}, {'items': 'wrong'}], schema)[0] == [{'items': 2}]


@pytest.mark.asyncio
@pytest.mark.parametrize('response', [json.dumps({'items': FIELDS}), '{broken json'])
async def test_native_schema_inference_checks_the_model_response(tmp_path, monkeypatch, response):
    extractor = LLMExtractor(settings=Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'out'))
    completion = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=response))]))
    monkeypatch.setattr(extractor, '_acompletion_with_retry', completion)
    if response.startswith('{broken'):
        with pytest.raises(ValueError, match='not valid JSON'):
            await extractor.infer_schema('Extract crash issues')
    else:
        schema = await extractor.infer_schema('Extract crash issues')
        check_output_schema(schema)
        assert extractor.schema_warnings


@pytest.mark.asyncio
@pytest.mark.parametrize('vision', [False, True])
async def test_invalid_explicit_schema_is_rejected_before_provider_call(tmp_path, monkeypatch, vision):
    extractor = LLMExtractor(settings=Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'out'))
    completion = AsyncMock()
    monkeypatch.setattr(extractor, '_acompletion_with_retry', completion)
    with pytest.raises(ValueError, match='Invalid output_schema at items'):
        if vision:
            await extractor.extract_from_screenshot(b'dummy', 'Extract', 'https://example.com', schema={'items': FIELDS})
        else:
            await extractor.extract('Content', 'Extract', 'https://example.com', schema={'items': FIELDS})
    completion.assert_not_awaited()
