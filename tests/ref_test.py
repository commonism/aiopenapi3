from __future__ import annotations

import pydantic_core

"""
This file tests that $ref resolution works as expected, and that
allOfs are populated as expected as well.
"""

import typing
from typing import ForwardRef

from pydantic import RootModel
from pydantic._internal._model_construction import ModelMetaclass

from aiopenapi3 import OpenAPI


def test_ref_resolution(openapi_version, petstore_expanded):
    """
    Tests that $refs are resolved as we expect them to be
    """
    petstore_expanded_spec = OpenAPI("/", petstore_expanded)

    ref = petstore_expanded_spec.paths["/pets"].get.responses["default"].content["application/json"].schema_

    assert type(ref._target) is openapi_version.schema
    assert ref.type == "object"
    assert len(ref.properties) == 2
    assert "code" in ref.properties
    assert "message" in ref.properties
    assert ref.required == ["code", "message"]

    code = ref.properties["code"]
    assert code.type == "integer"
    assert code.format == "int32"

    message = ref.properties["message"]
    assert message.type == "string"


def test_ref_setattr(petstore_expanded):
    """
    a Reference proxies attributes to its target
    """
    api = OpenAPI("/", petstore_expanded)
    api.components.schemas["Pet"].allOf[0].title = "a"
    assert api.components.schemas["NewPet"].title == "a"


def test_ref_setattr_v20(with_paths_security_v20):
    api = OpenAPI("/", with_paths_security_v20)
    (body,) = api._.createUser.operation.parameters
    body.schema_.title = "a"
    assert api._root.definitions["User"].title == "a"


def test_ref_through_unresolved_ref(with_schema_ref_unresolved):
    api = OpenAPI("/", with_schema_ref_unresolved)
    assert api.components.schemas["X"].get_type().model_validate({"x": "b"}).x == "b"


def test_allOf_resolution(petstore_expanded):
    """
    Tests that allOfs are resolved correctly
    """
    petstore_expanded_spec = OpenAPI("/", petstore_expanded)

    ref = petstore_expanded_spec.paths["/pets"].get.responses["200"].content["application/json"].schema_.get_type()

    # RootModel[List[ForwardRef('__types["Pet"]')]]
    assert type(ref) is ModelMetaclass

    assert issubclass(ref, RootModel)
    assert typing.get_origin(ref.model_fields["root"].annotation) is list

    pet = typing.get_args(ref.model_fields["root"].annotation)[0]
    if isinstance(pet, ForwardRef):
        pet = pet.__forward_value__
    else:
        # pydantic >= 2.0.3
        pass
    items = pet.model_fields

    assert sorted(items.keys()) == ["created", "id", "name", "tag"]

    def is_nullable(x):
        # Optional[…] or | None
        return typing.get_origin(x.annotation) == typing.Union and type(None) in typing.get_args(x.annotation)

    assert sorted(x[0] for x in filter(lambda y: is_nullable(y[1]), items.items())) == sorted(["created", "tag"]), (
        ref.model_json_schema()
    )

    def is_required(x):
        # not assign a default '= Field(default=…)' or '= …'
        return x.default == pydantic_core.PydanticUndefined

    assert sorted(x[0] for x in filter(lambda y: is_required(y[1]), items.items())) == sorted(["id", "name"]), (
        ref.model_json_schema()
    )

    assert items["id"].annotation is int
    assert items["name"].annotation is str
    assert items["tag"].annotation == str | None

    r = ref.model_validate([{"id": 1, "name": "dog"}, {"id": 2, "name": "cat", "tag": "x"}])
    assert len(r.root) == 2
    assert r.root[1].tag == "x"


def test_paths_content_schema_array_ref(openapi_version):
    import aiopenapi3.v30.general
    import aiopenapi3.v31.general
    import aiopenapi3.v32.general

    expected = {
        0: aiopenapi3.v30.general.Reference,
        1: aiopenapi3.v31.general.Reference,
        2: aiopenapi3.v32.general.Reference,
    }[openapi_version.minor]

    SPEC = f"""openapi: {openapi_version}
info:
  title: API
  version: 1.0.0
paths:
  /pets:
    get:
      description: "yes"
      operationId: findPets
      responses:
        '200':
          description: pet response
          content:
            application/json:
              schema:
                type: array
                items:
                  $ref: '#/components/schemas/Pet'
components:
  schemas:
    Pet:
      type: string
    """
    api = OpenAPI.loads("test.yaml", SPEC)
    assert api.paths["/pets"].get.responses["200"].content["application/json"].schema_.items.__class__ == expected
