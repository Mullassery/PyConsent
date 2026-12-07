"""The JSON Schemas and the Python validator must agree on the vectors."""

import json
from importlib import resources

import pytest

jsonschema = pytest.importorskip("jsonschema")

from pyconsent import ConsentValidationError, parse_record
from pyconsent.conformance import load_vectors
from pyconsent.taxonomy import DEFAULT_TAXONOMY


def schema(name):
    return json.loads(resources.files("pyconsent").joinpath(f"schema/{name}").read_text())


def test_schemas_are_valid():
    for name in ("consent.v1.schema.json", "consent-event.v1.schema.json"):
        jsonschema.Draft202012Validator.check_schema(schema(name))


def test_schema_purposes_match_the_default_taxonomy():
    names = schema("consent.v1.schema.json")["properties"]["purposes"]["propertyNames"]["enum"]
    assert set(names) == DEFAULT_TAXONOMY.purposes


def test_schema_and_validator_agree_on_every_vector_record():
    validator = jsonschema.Draft202012Validator(schema("consent.v1.schema.json"))
    for case in load_vectors()["cases"]:
        record = case["record"]
        if record is None:
            continue
        schema_ok = validator.is_valid(record)
        try:
            parse_record(record)
            python_ok = True
        except ConsentValidationError:
            python_ok = False
        assert schema_ok == python_ok, case["name"]
