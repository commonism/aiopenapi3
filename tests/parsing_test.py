"""
Tests parsing specs
"""

import importlib
import uuid

import pytest
from pydantic import ValidationError

from aiopenapi3 import OpenAPI, ReferenceResolutionError
from aiopenapi3.errors import OperationIdDuplicationError, OperationParameterValidationError

URLBASE = "/"


def test_parse_from_yaml(petstore_expanded):
    """
    Tests that we can parse a valid yaml file
    """
    spec = OpenAPI(URLBASE, petstore_expanded)


@pytest.mark.parametrize("field, value", [("openapi", 3.1), ("swagger", 2.0)])
def test_parsing_version_not_a_string(field, value):
    with pytest.raises(ValueError, match=f"{field} field must be a string, got {value}"):
        OpenAPI("/", {field: value, "info": {"title": "", "version": ""}, "paths": {}})


@pytest.mark.parametrize(
    "version, match",
    [
        ({"openapi": "3.9.0"}, "openapi version 3.9 not supported"),
        ({"openapi": "4.0.0"}, "openapi major version 4.0.0 not supported"),
        ({"swagger": "1.2"}, "swagger version 1.2 not supported"),
        ({}, "missing openapi/swagger field"),
    ],
)
def test_parsing_version_unsupported(with_parsing_version_missing, version, match):
    with pytest.raises(ValueError, match=match):
        OpenAPI("/", {**version, **with_parsing_version_missing})


def test_session_factory_invalid(petstore_expanded):
    with pytest.raises(ValueError, match="invalid return value annotation for session_factory"):
        OpenAPI("/", petstore_expanded, session_factory=lambda: None)


def test_parsing_v20_host_missing(with_parsing_host_missing_v20):
    api = OpenAPI("/", with_parsing_host_missing_v20)
    with pytest.raises(ValueError, match="no host in the description document or its url /"):
        api.url  # noqa: B018
    assert str(OpenAPI("https://example.org/api/", with_parsing_host_missing_v20).url) == "https://example.org/api/"


def test_parsing_parameter_content_reference(with_parsing_paths_parameter_content_reference):
    api = OpenAPI("/", with_parsing_paths_parameter_content_reference)
    schema = api._.a.parameters[0].content["application/json"].schema_
    assert schema.get_type() is api.components.schemas["Q"].get_type()


@pytest.mark.parametrize("version", ["v30", "v31", "v32"])
def test_parsing_parameter_style(version):
    module = importlib.import_module(f"aiopenapi3.{version}.parameter")
    parameter = {"name": "a", "in": "query", "schema": {"type": "string"}}
    assert module.Parameter.model_validate(parameter | {"style": "spaceDelimited"}).style == "spaceDelimited"
    with pytest.raises(ValidationError):
        module.Parameter.model_validate(parameter | {"style": "spaceDelimeted"})
    # a Header has simple style only
    with pytest.raises(ValidationError):
        module.Header.model_validate({"schema": {"type": "string"}, "style": "form"})

    # the default style depends on the location, the default explode on the style
    for in_, style, explode in (
        ("query", "form", True),
        ("cookie", "form", True),
        ("path", "simple", False),
        ("header", "simple", False),
    ):
        p = module.Parameter.model_validate(parameter | {"in": in_, "required": True})
        assert (p.style, p.explode) == (style, explode)
    p = module.Parameter.model_validate(parameter | {"style": "deepObject", "explode": True})
    assert (p.style, p.explode) == ("deepObject", True)
    # an explicit explode: false is kept
    assert module.Parameter.model_validate(parameter | {"explode": False}).explode is False
    h = module.Header.model_validate({"schema": {"type": "string"}})
    assert (h.style, h.explode) == ("simple", False)
    # style: cookie - v3.2+
    cookie = parameter | {"in": "cookie", "style": "cookie"}
    if version == "v32":
        assert module.Parameter.model_validate(cookie).style == "cookie"
    else:
        with pytest.raises(ValidationError):
            module.Parameter.model_validate(cookie)
    # not a dict - the validator leaves it to pydantic
    with pytest.raises(ValidationError):
        module.Parameter.model_validate("a")

    # the style must be one of the location
    with pytest.raises(ValidationError, match="not a style of the path"):
        module.Parameter.model_validate(parameter | {"in": "path", "required": True, "style": "form"})

    # spaceDelimited and pipeDelimited are defined with explode: false only
    for style in ("spaceDelimited", "pipeDelimited"):
        with pytest.raises(ValidationError, match=f"style {style} requires explode: false"):
            module.Parameter.model_validate(parameter | {"style": style, "explode": True})


def test_parsing_collection_format_v20():
    from aiopenapi3.v20.parameter import Header, Items, Parameter

    parameter = {"name": "a", "in": "query", "type": "array", "items": {"type": "string"}}
    assert Parameter.model_validate(parameter | {"collectionFormat": "multi"}).collectionFormat == "multi"
    with pytest.raises(ValidationError):
        Parameter.model_validate(parameter | {"collectionFormat": "comma"})
    # multi is for parameters only
    for cls in (Items, Header):
        with pytest.raises(ValidationError):
            cls.model_validate({"type": "string", "collectionFormat": "multi"})

    # multi repeats the parameter, the others join with their separator
    p = Parameter.model_validate(parameter | {"collectionFormat": "multi"})
    assert p._encode("a", ["x", "y"]) == {"a": ["x", "y"]}
    h = Header.model_validate({"type": "array", "items": {"type": "string"}, "collectionFormat": "ssv"})
    assert h._decode("x y") == ["x", "y"]


def test_parsing_paths_missing(with_schema_array):
    api = OpenAPI("/", with_schema_array)
    assert api.paths.paths == {}


def test_parsing_paths_invalid(with_parsing_paths_invalid):
    """
    Tests that broken specs fail to parse
    """
    with pytest.raises(ValidationError) as e:
        spec = OpenAPI(URLBASE, with_parsing_paths_invalid)


def test_parsing_paths_response_ref_invalid(with_parsing_paths_response_ref_invalid):
    """
    Tests that parsing fails correctly when a reference is broken
    """
    with pytest.raises(ReferenceResolutionError):
        spec = OpenAPI(URLBASE, with_parsing_paths_response_ref_invalid)


def test_parsing_wrong_parameter_name(with_parsing_paths_parameter_name_mismatch):
    """
    Tests that parsing fails if parameter name for path parameters aren't
    actually in the path.
    """
    with pytest.raises(OperationParameterValidationError, match="Parameter name not found in path: different"):
        spec = OpenAPI(URLBASE, with_parsing_paths_parameter_name_mismatch)


def test_parsing_paths_operationid_duplicate(with_parsing_paths_operationid_duplicate):
    """
    Tests that duplicate operation Ids are an error
    """
    with pytest.raises(OperationIdDuplicationError, match="dupe"):
        spec = OpenAPI(URLBASE, with_parsing_paths_operationid_duplicate)


def test_parsing_path_parameter_name_with_underscores(with_parsing_path_parameter_name_with_underscores):
    """
    Tests that path parameters with underscores in them are accepted
    """
    spec = OpenAPI(URLBASE, with_parsing_path_parameter_name_with_underscores)


def test_parsing_paths_content_schema_object(with_parsing_paths_content_schema_object):
    """
    Tests that `example` exists.
    """
    spec = OpenAPI(URLBASE, with_parsing_paths_content_schema_object)
    schema = spec.paths["/check-dict"].get.responses["200"].content["application/json"].schema_
    assert isinstance(schema.example, dict)
    assert isinstance(schema.example["real"], float)

    schema = spec.paths["/check-str"].get.responses["200"].content["text/plain"]
    assert isinstance(schema.example, str)


def test_parsing_paths_content_schema_float_validation(with_parsing_paths_content_schema_float_validation):
    """
    Tests that `minimum` and similar validators work with floats.
    """
    spec = OpenAPI(URLBASE, with_parsing_paths_content_schema_float_validation)
    properties = spec.paths["/foo"].get.responses["200"].content["application/json"].schema_.properties

    assert isinstance(properties["integer"].minimum, int)
    assert isinstance(properties["integer"].maximum, int)
    assert isinstance(properties["real"].minimum, float)
    assert isinstance(properties["real"].maximum, float)


def test_parsing_with_links(with_parsing_paths_links):
    """
    Tests that "links" parses correctly
    """
    spec = OpenAPI(URLBASE, with_parsing_paths_links)

    assert "exampleWithOperationRef" in spec.components.links
    assert spec.components.links["exampleWithOperationRef"].operationRef == "/with-links"

    response_a = spec.paths["/with-links"].get.responses["200"]
    assert "exampleWithOperationId" in response_a.links
    assert response_a.links["exampleWithOperationId"].operationId == "withLinksTwo"

    response_b = spec.paths["/with-links-two/{param}"].get.responses["200"]
    assert "exampleWithRef" in response_b.links
    assert response_b.links["exampleWithRef"]._target == spec.components.links["exampleWithOperationRef"]


def test_parsing_paths_links_invalid(with_parsing_paths_links_invalid):
    """
    Tests that broken "links" values error properly
    """
    with pytest.raises(ValidationError) as e:
        spec = OpenAPI(URLBASE, with_parsing_paths_links_invalid)

    assert all(
        i in str(e.value)
        for i in [
            "operationId and operationRef are mutually exclusive, only one of them is allowed",
            "operationId and operationRef are mutually exclusive, one of them must be specified",
        ]
    )


def test_securityparameters(with_paths_security):
    OpenAPI(URLBASE, with_paths_security)


def test_callback(with_paths_callback):
    OpenAPI(URLBASE, with_paths_callback)


def test_schema_paths_extended(api_version):
    DOC = f"""{api_version}
info:
  title: ''
  version: 0.0.0
paths:
    x-codegen-contextRoot: /apis/registry/v2
"""
    api = OpenAPI.loads("test.yaml", DOC)
    print(api)


def test_schema_allof_discriminator(with_schema_allof_discriminator):
    api = OpenAPI(URLBASE, with_schema_allof_discriminator)

    schema = api.components.schemas["Object1"]
    type_ = schema.get_type()
    subtypeProperties = schema.properties["subtypeProperties"].get_type()(property1a="1a", property1b="1b")

    obj1 = type_(
        type="obj1",
        subtypeProperties=subtypeProperties,
        id=str(uuid.uuid4()),
    )
    data = obj1.model_dump_json()
    obj1_ = api.components.schemas["ObjectBaseType"].get_type().model_validate_json(data)


def test_parsing_properties_empty_name(with_parsing_schema_properties_name_empty):
    with pytest.raises(ValueError, match=r"empty property name"):
        OpenAPI("/", with_parsing_schema_properties_name_empty)


def test_schema_array(with_schema_array):
    api = OpenAPI(URLBASE, with_schema_array)


def test_parsing_paths_content_nested_array_ref(openapi_version, with_parsing_paths_content_nested_array_ref):
    import aiopenapi3.v30.general
    import aiopenapi3.v31.general
    import aiopenapi3.v32.general

    expected = {
        0: aiopenapi3.v30.general.Reference,
        1: aiopenapi3.v31.general.Reference,
        2: aiopenapi3.v32.general.Reference,
    }[openapi_version.minor]

    OpenAPI("/", with_parsing_paths_content_nested_array_ref)


def test_parsing_schema_names(with_parsing_schema_names):
    OpenAPI("/", with_parsing_schema_names)


def test_pydantic_classes():
    import types
    from typing import Annotated, ForwardRef, Literal, Union

    from pydantic import BaseModel, Field

    Dog = types.new_class(
        "Dog",
        (BaseModel,),
        {},
        lambda ns: ns.update(
            {
                "__annotations__": {"type": Literal["dog"], "good": int},
                "type": Field(default="dog"),
                "good": Field(default=100),
            }
        ),
    )

    Cat = types.new_class(
        "Cat",
        (BaseModel,),
        {},
        lambda ns: ns.update(
            {
                "__annotations__": {"type": Literal["cat"], "bad": int},
                "type": Field(default="cat"),
                "bad": Field(default=100),
            }
        ),
    )

    Pet = types.new_class(
        "Pet",
        (BaseModel,),
        {},
        lambda ns: ns.update(
            {
                "model_config": {"undefined_types_warning": False},
                "__annotations__": {
                    "root": Annotated[
                        Union[ForwardRef('__types["Dog"]'), ForwardRef('__types["Cat"]')], Field(discriminator="type")
                    ],
                },
            }
        ),
    )

    Pet.model_rebuild(_types_namespace={"__types": {"Dog": Dog, "Cat": Cat}})

    dog0 = Dog(root={"type": "dog", "good": 400})
    p0 = dog0.model_dump()
    pet0 = Pet.model_validate({"root": p0})
    assert pet0.root == dog0
