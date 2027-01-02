import copy
import json
import typing
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pydantic
import pytest
import yarl
from pydantic import ValidationError

import aiopenapi3
from aiopenapi3 import OpenAPI
from aiopenapi3.errors import ResponseSchemaError


def test_invalid_response(httpx2_mock, petstore_expanded):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json={"foo": 1})
    api = OpenAPI("test.yaml", petstore_expanded, session_factory=httpx2.Client)

    with pytest.raises(ResponseSchemaError) as r:
        p = api._.find_pet_by_id(data={}, parameters={"id": 1})


def test_schema_without_properties(httpx2_mock):
    """
    Tests that a response model is generated, and responses parsed correctly, for
    response schemas without properties
    """
    api = OpenAPI.load_file(
        "/test.yaml",
        Path("paths-content-schema-property-without-properties.yaml"),
        loader=aiopenapi3.FileSystemLoader(Path("tests/fixtures")),
        session_factory=httpx2.Client,
    )
    httpx2_mock.add_response(
        headers={"Content-Type": "application/json"},
        json={
            "example": "it worked",
            "no_properties": {},
        },
    )

    result = api._.noProps()
    assert result.example == "it worked"

    # the schema without properties did get its own named type defined
    # assert type(result.no_properties).__name__ == "has_no_properties"

    # and it has no fields
    assert len(type(result.no_properties).model_fields) == 0


def test_schema_anyof(with_schema_oneOf_properties):
    api = OpenAPI("/", with_schema_oneOf_properties)
    s = api.components.schemas["AB"]
    t = s.get_type()

    # the semantics …


#    A = next(filter(lambda x: x.type_.__name__ == "A", t.model_fields["root"].sub_fields))
#    kwargs = {"ofA": 1, "id": 2}
#    obj = A.type_(**kwargs)
#    assert obj.model_dump() == kwargs
#    ab = t(__root__=obj)
#    assert ab


def test_schema_recursion(with_schema_recursion):
    #    with pytest.raises(RecursionError):
    api = OpenAPI("/", with_schema_recursion)

    a = api.components.schemas["A"].get_type().model_construct(ofA=1)
    b = api.components.schemas["B"].get_type().model_construct(ofB=2, a=a)
    assert b.a.ofA == 1

    D = api.components.schemas["D"].get_type()
    d = api.components.schemas["D"].get_type().model_construct(E="e", F=[D(E="esub")])
    assert d.F[0].E == "esub"


def test_schema_self_recursion(with_schema_self_recursion):
    api = OpenAPI("/", with_schema_self_recursion)

    with pytest.raises(RecursionError):
        api.components.schemas["Self"].get_type().model_construct()

    with pytest.raises(RecursionError):
        api.components.schemas["Any"].get_type().model_construct()


def test_schema_string_pattern(with_schema_string_pattern):
    api = OpenAPI("/", with_schema_string_pattern)
    GUID = api.components.schemas["GUID"].get_type()
    GUID.model_validate(str(uuid.uuid4()))

    with pytest.raises(ValidationError):
        GUID.model_validate(str(uuid.uuid4()).replace("-", "@"))


def test_schema_regex_engine(with_schema_regex_engine):
    api = OpenAPI("/", with_schema_regex_engine)
    Root = api.components.schemas["Root"].get_type()

    Root.model_validate("Passphrase: test!")

    with pytest.raises(ValidationError):
        Root.model_validate("P_ssphrase:")

    Object = api.components.schemas["Object"].get_type()
    Object.model_validate({"v": "Passphrase: test!"})

    with pytest.raises(ValidationError):
        Object.model_validate({"v": "P_ssphrase:"})

    import pydantic_core._pydantic_core

    with pytest.raises(pydantic_core._pydantic_core.SchemaError, match="error: unclosed character class$"):
        t = Root.model_fields["root"]
        assert t.annotation is str
        assert isinstance(t.metadata[0].pattern, str)
        pattern = t.metadata[0].pattern
        from typing import Annotated

        C = Annotated[str, pydantic.Field(pattern=pattern)]
        pydantic.create_model("C", __base__=(pydantic.RootModel[C],))


def test_schema_type_list(with_schema_type_list):
    api = OpenAPI("/", with_schema_type_list)
    _Any = api.components.schemas["Any"]
    Any = _Any.get_type()
    a = Any.model_validate("1")
    print(a)
    A = Any.model_validate(1)
    print(A)


def test_schema_type_missing(with_schema_type_missing):
    """
    https://stackoverflow.com/questions/47374980/schema-object-without-a-type-attribute-in-swagger-2-0

    :param with_schema_type_missing:
    :return:
    """
    api = OpenAPI("/", with_schema_type_missing)
    t = api.components.schemas["Any"].get_type()
    v = t.model_validate({"id": 1})
    assert v.root.id == 1
    v = t.model_validate("1")


def test_schema_type_string_format_byte_base64(with_schema_type_string_format_byte_base64):
    api = OpenAPI("/", with_schema_type_string_format_byte_base64)
    b64 = api.components.schemas["Base64Property"].get_type()
    RAW = "test"
    B64 = {"data": "dGVzdA=="}
    v = b64.model_validate(B64)
    assert v.model_dump() == B64
    assert v.data == RAW

    v = b64(**B64)
    assert v.model_dump() == B64
    assert v.data == RAW

    v = b64.model_construct(data="test")
    assert v.model_dump() == B64
    assert v.data == RAW

    b64 = api.components.schemas["Base64Root"].get_type()
    v = b64.model_construct(root=RAW)
    assert v.model_dump() == B64["data"]
    assert v.root == RAW


def test_schema_Of_parent_properties(with_schema_Of_parent_properties):
    # this is supposed to work
    #    with pytest.raises(ValueError, match="__root__ cannot be mixed with other fields"):
    # FIXME
    api = OpenAPI("/", with_schema_Of_parent_properties)


def _test_schema_with_additionalProperties(api):
    def gettype(name):
        from aiopenapi3 import v20

        if isinstance(api._root, v20.Root):
            return api._root.definitions[name]
        else:
            return api.components.schemas[name]

    A = gettype("A").get_type()
    assert issubclass(A, pydantic.RootModel)
    a = A({"a": 1})
    with pytest.raises(ValidationError):
        A({"1": {"1": 1}})

    B = gettype("B").get_type()
    assert issubclass(B, pydantic.RootModel)
    b = B({"As": a})

    with pytest.raises(ValidationError):
        B({"1": 1})

    C = gettype("C").get_type()
    assert issubclass(C, pydantic.BaseModel) and not issubclass(C, pydantic.RootModel)
    with pytest.raises(ValidationError):
        C(i="!")  # not integer

    c = C(dict=1)
    assert "dict" in c.aio3_additionalProperties

    c = C(i=0, bar={"A": "B"})
    assert c.aio3_additionalProperties["bar"] == {"A": "B"}

    D = gettype("D").get_type()
    assert issubclass(D, pydantic.BaseModel) and not issubclass(D, pydantic.RootModel)
    D()

    with pytest.raises(ValidationError):
        D(dict=1)

    Translation = gettype("Translation").get_type()
    assert issubclass(Translation, pydantic.RootModel)
    t = Translation({"en": "yes", "fr": "qui"})

    import errno
    import os

    data = {v: {"code": k, "text": os.strerror(k)} for k, v in errno.errorcode.items()}

    Errors = gettype("Errors").get_type()
    assert issubclass(Errors, pydantic.RootModel)

    e = Errors(data)
    assert isinstance(e.root["ENODEV"], pydantic.BaseModel)

    Errnos = gettype("Errnos").get_type()
    assert issubclass(Errnos, pydantic.RootModel)
    Errno = gettype("Errno").get_type()
    e = Errnos(data)

    e = Errno(code=errno.EIO, text=errno.errorcode[errno.EIO])

    with pytest.raises(ValidationError, match=r"a\W+Extra inputs are not permitted"):
        Errno(code=errno.EIO, text=errno.errorcode[errno.EIO], a=1)

    with pytest.raises(ValidationError, match=r"text\W+Field required"):
        Errno(code=errno.EIO)

    with pytest.raises(ValidationError):
        Errnos({"1": 1})

    with pytest.raises(ValidationError):
        Errnos({"1": {"1": 1}})


def test_schema_with_additionalProperties(with_schema_additionalProperties):
    api = OpenAPI("/", with_schema_additionalProperties)
    _test_schema_with_additionalProperties(api)


def test_schema_with_additionalProperties_v20(with_schema_additionalProperties_v20):
    api = OpenAPI("/", with_schema_additionalProperties_v20)
    _test_schema_with_additionalProperties(api)


def test_schema_with_empty(with_schema_empty):
    OpenAPI("/", with_schema_empty)


def test_schema_with_extensions(with_schema_extensions):
    api = OpenAPI("/", with_schema_extensions)
    assert api._root.extensions["root"] == "root"
    assert api.servers[0].extensions["Server"] == "Server"

    assert api.components.schemas["X"].extensions["Schema"] == "Schema"
    assert api.components.schemas["Y"].properties["Z"].extensions["Add"] == "Add"
    assert api.components.securitySchemes["user"].root.extensions["SecurityScheme"] == "SecurityScheme"
    assert api.components.parameters["X"].extensions["Parameter"] == "Parameter"
    assert api.paths.extensions["Paths"] == "Paths"
    assert api.paths["/x"].extensions["PathItem"] == "PathItem"
    assert api.paths["/x"].post.extensions["Operation"] == "Operation"
    assert api.paths["/x"].post.requestBody.extensions["requestBody"] == "requestBody"

    assert api.paths["/x"].post.requestBody.content["multipart/form-data"].extensions["MediaType"] == "MediaType"
    assert api.paths["/x"].post.responses["200"].extensions["Response"] == "Response"


def test_schema_properties_default(with_schema_properties_default):
    api = OpenAPI("/", with_schema_properties_default)
    a = api.components.schemas["Number"].model({})
    assert a.code == 1


def test_schema_yaml12(openapi_version, with_schema_yaml12):
    from aiopenapi3.plugin import Document

    class OnDocument(Document):
        def parsed(self, ctx):
            ctx.document["openapi"] = str(openapi_version)

    from aiopenapi3.loader import FileSystemLoader, YAML12Loader

    OpenAPI.load_file(
        "/test.yaml",
        with_schema_yaml12,
        loader=FileSystemLoader(Path("tests/fixtures"), yload=YAML12Loader),
        plugins=[OnDocument()],
    )


def test_schema_property_name_is_type(with_schema_property_name_is_type):
    OpenAPI("/", with_schema_property_name_is_type)


def test_schema_with_additionalProperties_and_named_properties(with_schema_additionalProperties_and_named_properties):
    api = OpenAPI("/", with_schema_additionalProperties_and_named_properties)

    A = api.components.schemas["A"].get_type()
    A.model_validate({"1": 1})
    A.model_validate({"1": 1, "5": 5, "B": "test"})

    B = api.components.schemas["B"].get_type()
    data = typing.get_args(B.model_fields["data"].annotation)[0](b0="string", b1=0)
    b = B(data=data, foo="bar", bar={"a": "a"})
    assert b.aio3_additionalProperties["foo"] == "bar"


def test_schema_additionalProperties_nullable_allof(with_schema_additionalProperties_nullable_allof):
    """
    Inline additionalProperties schema with nullable+allOf+$ref must produce a fully
    resolved Pydantic model (regression test for _get_combined_attributes omitting
    additionalProperties from schema traversal).
    """
    api = OpenAPI("/", with_schema_additionalProperties_nullable_allof)

    for op in ["implicit-allOf", "explicit-allOf", "explicit-oneOf"]:
        schema = api._[op].return_value()
        value_type = schema.additionalProperties.get_type()

        assert value_type.__pydantic_complete__ is True

        # map model accepts null values for the map entries
        map_type = schema.get_type()
        result = map_type.model_validate({"obj": {"a": "ABC"}, "none": None})
        assert result.root["none"] is None
        assert result.root["obj"].root.a == "ABC"


def test_schema_with_patternProperties(with_schema_patternProperties):
    api = OpenAPI("/", with_schema_patternProperties)
    A = api.components.schemas["A"].get_type()
    O = api.components.schemas["O"].get_type()
    a = A.model_validate({"I_5": 100})
    assert list(a.aio3_patternProperty("^I_")) == [("I_5", 100)]
    assert sorted(typing.get_args(a.aio3_patternProperty.__annotations__["item"])) == ["^I_", "^S_"]

    assert a.aio3_patternProperties == {"^S_": [], "^I_": [("I_5", 100)]}
    assert A.model_validate({"S_5": "s"}).aio3_patternProperties == {"^S_": [("S_5", "s")], "^I_": []}

    with pytest.raises(ValidationError):
        A.model_validate({"X_5": {1: 2}})

    o = O.model_validate({"O_5": {1: 2}})
    assert isinstance(o, pydantic.BaseModel)

    with pytest.raises(ValidationError):
        O.model_validate({"X_5": {1: 2}})


def test_schema_discriminated_union(with_schema_discriminated_union):
    api = OpenAPI("/", with_schema_discriminated_union)


def test_schema_discriminated_union_discriminator_name(with_schema_discriminated_union_discriminator_name):
    api = OpenAPI("/", with_schema_discriminated_union_discriminator_name)


def test_schema_discriminated_union_invalid_array(with_schema_discriminated_union_invalid_array):
    with pytest.raises(aiopenapi3.errors.SpecError):
        api = OpenAPI("/", with_schema_discriminated_union_invalid_array)


def test_schema_discriminated_union_warnings(with_schema_discriminated_union_warning, openapi_version):
    from aiopenapi3.errors import DiscriminatorWarning

    s = copy.deepcopy(with_schema_discriminated_union_warning)
    api = OpenAPI("/", s)

    s = copy.deepcopy(with_schema_discriminated_union_warning)
    s["components"]["schemas"]["B"]["properties"]["object_type"]["enum"] = ["f"]
    with pytest.warns(
        DiscriminatorWarning,
        match=r"Discriminated Union member key property enum mismatches property mapping \S+ \!= \S+",
    ):
        api = OpenAPI("/", s)

    s = copy.deepcopy(with_schema_discriminated_union_warning)
    del s["components"]["schemas"]["B"]["properties"]["object_type"]["enum"]
    with pytest.warns(
        DiscriminatorWarning, match=r"Discriminated Union member \S+ without const/enum key property \S+"
    ):
        api = OpenAPI("/", s)

    if (openapi_version.major, openapi_version.minor, openapi_version.patch) >= (3, 1, 0):
        s = copy.deepcopy(with_schema_discriminated_union_warning)
        s["components"]["schemas"]["C"]["properties"]["object_type"]["const"] = "f"
        with pytest.warns(
            DiscriminatorWarning,
            match=r"Discriminated Union member key property const mismatches property mapping \S+ \!= \S+",
        ):
            api = OpenAPI("/", s)


def test_schema_discriminated_union_merge(with_schema_discriminated_union_merge, openapi_version):
    from aiopenapi3.errors import DiscriminatorWarning

    with pytest.warns(
        DiscriminatorWarning, match=r"Discriminated Union member \S+ without const/enum key property \S+"
    ):
        api = OpenAPI("/", with_schema_discriminated_union_merge)


def test_schema_discriminated_union_deep(with_schema_discriminated_union_deep):
    api = OpenAPI("/", with_schema_discriminated_union_deep)
    Dog = api.components.schemas["Dog"].get_type()
    Pet = api.components.schemas["Pet"].get_type()
    dog = Dog.model_construct()
    pet = Pet(dog)

    d = Dog.model_construct()


def test_schema_create_update_read(with_schema_create_update_read):
    api = OpenAPI("/", with_schema_create_update_read)
    A = api.components.schemas["A"].get_type()
    AB = api.components.schemas["AB"].get_type()
    A.model_validate({"a": "a"})
    with pytest.raises(ValidationError):
        AB.model_validate({"a": "a"})
    with pytest.raises(ValidationError):
        AB.model_validate({"b": "b"})
    AB.model_validate({"b": "b", "a": "a"})


def test_schema_constraints(with_schema_constraints):
    api = OpenAPI("/", with_schema_constraints)
    A = (_A := api.components.schemas["A"]).get_type()

    for i in [0, 1, 5, 6, 10, 11]:
        if _A.maxLength >= i >= _A.minLength:
            A("i" * i)
        else:
            with pytest.raises(ValidationError):
                A("i" * i)

    B = (_B := api.components.schemas["B"]).get_type()
    for i in range(12):
        if _B.exclusiveMaximum > i > _B.exclusiveMinimum:
            B(i)
        else:
            with pytest.raises(ValidationError):
                B(i)

    C = (_C := api.components.schemas["C"]).get_type()
    for i in range(12):
        if i % _C.multipleOf != 0:
            with pytest.raises(ValidationError):
                C(i)
        else:
            C(i)


def test_schema_constraints_exclusive(with_schema_constraints_exclusive_vXX):
    api = OpenAPI("/", with_schema_constraints_exclusive_vXX)
    schemas = api._root.definitions if "swagger" in with_schema_constraints_exclusive_vXX else api.components.schemas
    A = schemas["A"].get_type()
    for i in range(12):
        if i in (4, 6, 8):
            A(i)
        else:
            with pytest.raises(ValidationError):
                A(i)


def _number_limits(schemas, limits):
    for name, valid, invalid in limits:
        m = schemas[name].get_type()
        for v in valid:
            assert m.model_validate(v).root == v
        for v in invalid:
            with pytest.raises(ValidationError):
                m.model_validate(v)


def test_schema_number_limits(openapi_version, with_schema_number_limits):
    spec = copy.deepcopy(with_schema_number_limits)
    schemas = spec["components"]["schemas"]
    if openapi_version.minor == 0:
        schemas["Exclusive"] = {"type": "integer", "minimum": 0.5, "exclusiveMinimum": True}
        schemas["Exclusive"].update(maximum=6.5, exclusiveMaximum=True)
        schemas["Nullable"] = {"type": "integer", "nullable": True, "minimum": 0.5}
    else:
        schemas["Exclusive"] = {"type": "integer", "exclusiveMinimum": 0.5, "exclusiveMaximum": 6.5}
        schemas["Nullable"] = {"type": ["integer", "null"], "minimum": 0.5}
    api = OpenAPI("/", spec)
    _number_limits(
        api.components.schemas,
        [
            ("Even", [2, 4, 8], [0, 3, 10]),
            ("Zero", [0], [-1, 1]),
            ("Fraction", [3, 6], [0, 4, 9]),
            ("Negative", [-6, -1], [-7, 0]),
            ("Exclusive", [1, 6], [0, 7]),
            ("Nullable", [1, None], [0]),
        ],
    )
    # the description document keeps its limits
    assert api.components.schemas["Fraction"].minimum == 0.5


def test_schema_number_limits_v20(with_schema_number_limits_v20):
    api = OpenAPI("/", with_schema_number_limits_v20)
    _number_limits(
        api._root.definitions,
        [
            ("Zero", [0], [-1, 1]),
            ("Fraction", [3, 6], [0, 4, 9]),
            ("Negative", [-6, -1], [-7, 0]),
            ("Exclusive", [1, 6], [0, 7]),
        ],
    )


def test_schema_number_fractional(openapi_version, with_schema_number_fractional):
    spec = copy.deepcopy(with_schema_number_fractional)
    if openapi_version.minor >= 1:
        # numbers since 3.1, booleans in 3.0
        spec["components"]["schemas"]["Speed"].update(exclusiveMinimum=0.125, exclusiveMaximum=1.625)
    speed = OpenAPI("/", spec).components.schemas["Speed"]
    assert speed.multipleOf == 0.25
    if openapi_version.minor >= 1:
        assert (speed.exclusiveMinimum, speed.exclusiveMaximum) == (0.125, 1.625)


def test_schema_number_fractional_v20(with_schema_number_fractional_v20):
    api = OpenAPI("/", with_schema_number_fractional_v20)
    assert api._root.definitions["Speed"].multipleOf == 0.25
    op = api.paths["/speed"].get
    speed, speeds = op.parameters
    for i in (speed, speeds.items, op.responses["200"].headers["X-Speed"]):
        assert (i.minimum, i.maximum, i.multipleOf) == (0.25, 1.5, 0.25)


def test_schema_enum(with_schema_enum):
    api = OpenAPI("/", with_schema_enum)
    Integer = api.components.schemas["Integer"].get_type()
    Integer(2)
    with pytest.raises(ValidationError):
        Integer(5)
    with pytest.raises(ValidationError):
        Integer(None)

    String = api.components.schemas["String"].get_type()
    String("a")
    with pytest.raises(ValidationError):
        String("c")
    with pytest.raises(ValidationError):
        String(None)

    Nullable = api.components.schemas["Nullable"]
    Nullable.model("a")
    Nullable.model(None)
    with pytest.raises(ValidationError):
        Nullable.model("c")

    Mixed = api.components.schemas["Mixed"].get_type()
    Mixed(1)
    Mixed("good")
    Mixed("yes")
    Mixed(True)
    Mixed(None)
    with pytest.raises(ValidationError):
        Mixed(2)


def test_schema_enum_object(with_schema_enum_object):
    with pytest.raises(NotImplementedError, match="complex enums/const are not supported"):
        api = OpenAPI("/", with_schema_enum_object)


def test_schema_enum_array(with_schema_enum_array):
    with pytest.raises(NotImplementedError, match="complex enums/const are not supported"):
        api = OpenAPI("/", with_schema_enum_array)


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_schema_pathitems(httpx2_mock, with_schema_pathitems):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json={"foo": "bar"})
    api = OpenAPI("/", with_schema_pathitems, session_factory=httpx2.Client)
    assert list(api._) == ["b"]
    req = api.createRequest(("/a", "get"))
    r = req()

    req = api.createRequest("b")
    r = req()
    r = api._.b()


def test_schema_baseurl_v20(with_schema_baseurl_v20):
    api = OpenAPI("/", with_schema_baseurl_v20, session_factory=httpx2.Client)
    assert api.url == yarl.URL("https://api.example.com:81/v1")


def test_schema_ref_nesting(with_schema_ref_nesting):
    for i in range(10):
        OpenAPI("/", with_schema_ref_nesting)


def test_schema_ref_chain(httpx2_mock, with_schema_ref_chain):
    httpx2_mock.add_response(json={"R": 2})
    api = OpenAPI("/", with_schema_ref_chain, session_factory=httpx2.Client)
    assert api._.color(parameters={"r": 1}, data={"R": 1}).R == 2
    request = httpx2_mock.get_requests()[-1]
    assert (request.url.params["r"], json.loads(request.content)) == ("1", {"R": 1})


@pytest.mark.parametrize(
    "schema, input, output, okay",
    [
        ("object", None, None, True),
        ("object", {"attr": "a"}, {"attr": "a"}, True),
        ("object", {"attr": None}, {"attr": None}, True),
        ("object", {}, {}, False),
        ("integer", None, None, True),
        ("integer", 1, 1, True),
        ("boolean", None, None, True),
        ("boolean", True, True, True),
        ("string", None, None, True),
        ("string", "a", "a", True),
        ("array", None, None, True),
        ("array", [], [], True),
        ("array", [None], [None], True),
        ("union", 1, 1, True),
        ("union", "a", "a", True),
        ("union", None, None, True),
        ("multi", 1, 1, True),
        ("multi", "a", "a", True),
        ("multi", None, None, True),
        ("null", None, None, True),
    ],
)
def test_schema_nullable(with_schema_nullable, schema, input, output, okay):
    api = OpenAPI("/", with_schema_nullable)  # , plugins=[NullableRefs()])

    if schema in ("multi", "null") and not api.openapi.startswith("3.1"):
        pytest.skip("version")

    m = api.components.schemas[schema]
    t = m.get_type()
    if okay:
        m.model(input)
    else:
        with pytest.raises(ValidationError):
            m.model(input)


def test_schema_oneOf(with_schema_oneOf):
    api = OpenAPI("/", with_schema_oneOf)
    al = api.components.schemas["AL"]
    t = al.get_type()
    m = t.model_validate([{"type": "a", "value": 1}])

    ab = api.components.schemas["AB"]
    t = ab.get_type()
    m = t.model_validate([{"type": "a", "value": 1}])
    m = t.model_validate({"type": "a", "value": 1})
    m = t.model_validate("string")

    with pytest.raises(ValidationError):
        t.model_validate({"type": "a", "value": "a"})

    with pytest.raises(ValidationError):
        t.model_validate([{"type": "a", "value": "a"}])

    with pytest.raises(ValidationError):
        t.model_validate(1)

    with pytest.raises(ValidationError):
        t.model_validate(1.1)

    with pytest.raises(ValidationError):
        t.model_validate(True)


def test_schema_oneOf_nullable(with_schema_oneOf_nullable):
    api = OpenAPI("/", with_schema_oneOf_nullable)

    s = api.components.schemas["object"]
    t = s.get_type()
    n = s.model({"typed": None})
    m = s.model({"typed": "4"})
    assert not isinstance(m, pydantic.RootModel)
    m = s.model({"typed": "5"})
    assert not isinstance(m, pydantic.RootModel)
    with pytest.raises(ValidationError):
        s.model({"typed": "6"})

    s = api.components.schemas["enumed"]
    t = s.get_type()
    s.model("5")
    s.model(None)
    with pytest.raises(ValidationError):
        s.model("4")


def test_schema_oneOf_mixed(with_schema_oneOf_mixed):
    api = OpenAPI("/", with_schema_oneOf_mixed)

    s = api.components.schemas["object"]
    t = s.get_type()
    m = s.model({"typed": 4})
    assert not isinstance(m, pydantic.RootModel)
    m = s.model({"typed": "5"})
    assert not isinstance(m, pydantic.RootModel)
    with pytest.raises(ValidationError):
        s.model({"typed": "6"})


def test_schema_anyOf(with_schema_anyOf):
    api = OpenAPI("/", with_schema_anyOf)
    oa = api.components.schemas["OA"]
    toa = oa.get_type()
    m = toa.model_validate({"type": "a", "value": 1})
    m = toa.model_validate(None)
    with pytest.raises(ValidationError):
        toa.model_validate({"type": "a", "value": 5})

    ob = api.components.schemas["OB"]
    tob = ob.get_type()
    m = tob.model_validate("b")
    m = tob.model_validate(None)
    with pytest.raises(ValidationError):
        tob.model_validate("a")

    ol = api.components.schemas["OL"]
    tol = ol.get_type()
    m = tol.model_validate([{"type": "a", "value": 1}])


def test_schema_anyOf_discriminator(with_schema_anyOf_discriminator):
    X = OpenAPI("/", with_schema_anyOf_discriminator).components.schemas["X"].get_type()
    assert X.model_validate({"type": "B", "value": "b"}).root.value == "b"
    # the discriminator selects A, there is no fallback to B
    with pytest.raises(ValidationError, match="A.value"):
        X.model_validate({"type": "A", "value": "a"})


def test_schema_dictionary_nullable(with_schema_dictionary_nullable):
    X = OpenAPI("/", with_schema_dictionary_nullable).components.schemas["X"].get_type()
    assert X.model_validate({"a": 1}).root == {"a": 1}
    assert X.model_validate(None).root is None
    with pytest.raises(ValidationError):
        X.model_validate({"a": "b"})


def test_schema_array_self_reference(with_schema_array_self_reference):
    X = OpenAPI("/", with_schema_array_self_reference).components.schemas["X"].get_type()
    assert X.model_validate([[], [[]]]).model_dump() == [[], [[]]]
    with pytest.raises(ValidationError):
        X.model_validate([1])


def test_schema_property_names(with_schema_property_names):
    # names pydantic does not accept are renamed, the alias is the name
    data = {"_id": 1, "model_x": 2, "copy": 3, "a-b": 4}
    X = OpenAPI("/", with_schema_property_names).components.schemas["X"].get_type()
    x = X.model_validate(data)
    assert (x.id_, x.xmodel_x, x.copy_, x.a_b) == (1, 2, 3, 4)
    assert x.model_dump(by_alias=True) == data


def test_schema_type_unknown(with_schema_type_unknown):
    with pytest.raises(ValueError, match="unknown"):
        OpenAPI("/", with_schema_type_unknown)


def test_schema_type_validators(with_schema_type_validators):
    api = OpenAPI("/", with_schema_type_validators)

    t = (m := api.components.schemas["Integer"]).get_type()
    v = t.model_validate("10")
    with pytest.raises(ValidationError):
        v = t.model_validate("9")
    v = t()
    assert v.root == 10

    t = (m := api.components.schemas["Number"]).get_type()
    v = t.model_validate("10.")
    with pytest.raises(ValidationError):
        v = t.model_validate("9.99")

    t = (m := api.components.schemas["String"]).get_type()
    v = t.model_validate("valid")
    with pytest.raises(ValidationError):
        v = t.model_validate("invalid")

    t = (m := api.components.schemas["Any"]).get_type()

    v = t.model_validate("10")
    with pytest.raises(ValidationError):
        v = t.model_validate("9")

    v = t.model_validate("10.")
    with pytest.raises(ValidationError):
        v = t.model_validate("9.99")

    v = t.model_validate("valid")
    with pytest.raises(ValidationError):
        v = t.model_validate("invalid")

    v = t()
    assert v.root == 10


def test_schema_allof_string(with_schema_allof_string):
    api = OpenAPI("/", with_schema_allof_string)

    t = (m := api.components.schemas["allOfEnum"]).get_type()
    v = t.model_validate("valid")
    with pytest.raises(ValidationError):
        v = t.model_validate("invalid")

    t = (m := api.components.schemas["minLength"]).get_type()
    v = t.model_validate("valid")
    with pytest.raises(ValidationError):
        t.model_validate("_")

    t = (m := api.components.schemas["maxLength"]).get_type()
    v = t.model_validate("valid")
    with pytest.raises(ValidationError):
        t.model_validate("invalid")

    t = (m := api.components.schemas["mixLength"]).get_type()
    v = t.model_validate("valid")
    with pytest.raises(ValidationError):
        t.model_validate("invalid")
    with pytest.raises(ValidationError):
        t.model_validate("_")

    t = (m := api.components.schemas["allOfmixLength"]).get_type()
    v = t.model_validate("valid")
    with pytest.raises(ValidationError):
        t.model_validate("invalid")

    t = (m := api.components.schemas["allOfCombined"]).get_type()
    v = t.model_validate("valid")
    with pytest.raises(ValidationError):
        t.model_validate("invalid")

    t = (m := api.components.schemas["allOfMinMaxLength"]).get_type()
    v = t.model_validate("valid")
    with pytest.raises(ValidationError):
        t.model_validate("invalid")


def test_schema_allof_oneof_combined(with_schema_allof_oneof_combined):
    api = OpenAPI("/", with_schema_allof_oneof_combined)

    t = (m := api.components.schemas["AllOfResponse"]).get_type()
    t.model_validate({"retCode": 0, "data": {"string": ""}})
    with pytest.raises(ValidationError):
        t.model_validate({"retCode": 0, "data": {"a": {"a": "a"}}})
    with pytest.raises(ValidationError):
        t.model_validate({"data": {"a": {"a": "a"}}})
    with pytest.raises(ValidationError):
        t.model_validate({"retCode": 0, "data": 1})

    t = (m := api.components.schemas["ShutdownRequest"]).get_type()
    t.model_validate({"token": "1", "cmd": "shutdown", "data": {"delay": 0}})

    with pytest.raises(ValidationError):
        t.model_validate({"token": 1444, "cmd": "shutdown", "data": {"delay": 0}})
    with pytest.raises(ValidationError):
        t.model_validate({"token": "1", "cmd": "invalid", "data": {"delay": 0}})
    with pytest.raises(ValidationError):
        t.model_validate({"token": "1", "cmd": "shutdown", "data": {"delay": "invalid"}})


def test_schema_allof_oneof_properties():
    # allOf must apply to the oneOf subschemas when the schema has properties as well
    api = OpenAPI(
        "/",
        {
            "openapi": "3.1.0",
            "info": {"title": "", "version": ""},
            "paths": {},
            "components": {
                "schemas": {
                    "A": {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"]},
                    "X": {
                        "type": "object",
                        "properties": {"x": {"type": "string"}},
                        "required": ["x"],
                        "allOf": [{"$ref": "#/components/schemas/A"}],
                        "oneOf": [{"type": "object", "properties": {"b": {"type": "integer"}}, "required": ["b"]}],
                    },
                }
            },
        },
    )
    t = api.components.schemas["X"].get_type()
    t.model_validate({"x": "1", "a": 1, "b": 2})
    with pytest.raises(ValidationError):
        t.model_validate({"x": "1", "b": 2})
    with pytest.raises(ValidationError):
        t.model_validate({"x": "1", "a": "not-int", "b": 2})


def test_schema_boolean(with_schema_boolean):
    v = copy.deepcopy(with_schema_boolean)
    if v["openapi"] == "3.0.3":
        for i in [
            "PrefixitemsWithNoAdditionalItemsAllowed",
            "PrefixitemsWithBooleanSchemas",
            "UnevaluatedItemsTrue",
            "UnevaluatedPropertiesTrue",
        ]:
            del v["components"]["schemas"][i]
    OpenAPI("/", v)


def test_schema_boolean_v20(with_schema_boolean_v20):
    api = OpenAPI("/", with_schema_boolean_v20)

    A = api._root.definitions["A"].get_type()
    B = api._root.definitions["B"].get_type()

    A.model_validate({"a": 1})

    with pytest.raises(ValidationError):
        B.model_validate({"b": 1})


@pytest.mark.parametrize("value, fields", [(False, {"not_"}), (True, set()), ({"type": "string"}, {"type"})])
def test_schema_boolean_v20_additionalProperties(value, fields):
    # boolean schemas are converted to Schemas, additionalProperties is never a bool
    import aiopenapi3.v20

    s = aiopenapi3.v20.Schema.model_validate({"type": "object", "additionalProperties": value})
    assert isinstance(s.additionalProperties, aiopenapi3.v20.Schema)
    assert s.additionalProperties.model_fields_set == fields


def test_schema_date_types(with_schema_date_types):
    api = OpenAPI("/", with_schema_date_types)
    Integer = api.components.schemas["Integer"].get_type()
    Number = api.components.schemas["Number"].get_type()
    String = api.components.schemas["String"].get_type()

    now = datetime.now(tz=UTC)
    ts = now.timestamp()
    v = Integer.model_validate(c := int(ts))
    assert isinstance(v.root, datetime)
    assert v.model_dump() == c

    v = Number.model_validate(ts)
    assert isinstance(v.root, datetime)
    assert v.model_dump() == ts

    v = String.model_validate(str(ts))
    assert isinstance(v.root, datetime)
    assert v.model_dump_json()[1:-1] == now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def test_schema_date_time_local():
    import aiopenapi3.v31

    properties = {
        "dt": {"type": "string", "format": "date-time-local"},
        "t": {"type": "string", "format": "time-local"},
    }
    T = aiopenapi3.v31.Schema.model_validate({"type": "object", "properties": properties}).get_type()
    v = T(dt="2026-08-29T15:04:22", t="15:04:22")
    assert v.model_dump_json() == '{"dt":"2026-08-29T15:04:22","t":"15:04:22"}'
    with pytest.raises(ValidationError, match="timezone_naive"):
        T(dt="2026-08-29T15:04:22Z")
    with pytest.raises(ValidationError, match="timezone_naive"):
        T(dt="2026-08-29T15:04:22", t="15:04:22+01:00")


def test_schema_date_time_offset():
    import aiopenapi3.v31

    T = aiopenapi3.v31.Schema.model_validate({"type": "string", "format": "date-time"}).get_type()
    assert T.model_validate("2026-08-29T15:04:22+01:00").model_dump_json() == '"2026-08-29T15:04:22+01:00"'
    with pytest.raises(ValidationError, match="timezone_aware"):
        T.model_validate("2026-08-29T15:04:22")


def test_schema_discriminated_union_mapping_missing(with_schema_discriminated_union_mapping_missing, monkeypatch):
    """
    Without a mapping, the discriminator builds one from oneOf/anyOf. Before resolve has visited oneOf/anyOf,
    v3.1 entries are Schemas with a ref. model_fields_set is a set, its order depends on the hash seed;
    iterate it alphabetically, so discriminator comes before oneOf whatever the seed.
    """

    class Alphabetical(set):
        def __iter__(self):
            return iter(sorted(set.__iter__(self)))

    monkeypatch.setattr(
        aiopenapi3.base.ObjectBase,
        "model_fields_set",
        property(lambda self: Alphabetical(self.__pydantic_fields_set__)),
    )

    api = OpenAPI("/", with_schema_discriminated_union_mapping_missing)
    Pet = api.components.schemas["Pet"].get_type()
    assert isinstance(Pet.model_validate({"kind": "Dog"}).root, api.components.schemas["Dog"].get_type())


def test_schema_time_offset():
    import aiopenapi3.v31

    T = aiopenapi3.v31.Schema.model_validate({"type": "string", "format": "time"}).get_type()
    assert T.model_validate("15:04:22+01:00").model_dump_json() == '"15:04:22+01:00"'
    with pytest.raises(ValidationError, match="timezone_aware"):
        T.model_validate("15:04:22")


def test_schema_title_name_collision(with_schema_title_name_collision):
    api = OpenAPI("/", with_schema_title_name_collision)
    C = api.components.schemas["C"].get_type()
    C.model_validate({"a": 1})


def test_schema_discriminated_union_extends(with_schema_discriminated_union_extends):
    # AssertionError: A.c0
    api = OpenAPI("/", with_schema_discriminated_union_extends)


def test_schema_property_null(with_schema_property_null):
    api = OpenAPI("/", with_schema_property_null)


def test_schema_const_any(with_schema_const_any):
    api = OpenAPI("/", with_schema_const_any)


def test_schema_discriminated_union_name_ref(with_schema_discriminated_union_name_ref):
    # AssertionError: A.c0
    api = OpenAPI("/", with_schema_discriminated_union_name_ref)
