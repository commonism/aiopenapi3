"""
This file tests that paths are parsed and populated correctly
"""

import base64
import copy
import datetime
import pathlib
import re
import urllib.parse
import uuid

import httpx2
import pytest
import yarl

from aiopenapi3 import OpenAPI
from aiopenapi3.errors import (
    HeadersMissingError,
    HTTPClientError,
    HTTPServerError,
    OperationIdDuplicationError,
    OperationParameterValidationError,
    ReferenceResolutionError,
)
from aiopenapi3.plugin import Init

URLBASE = "/"


def test_paths_exist(petstore_expanded):
    """
    Tests that paths are parsed correctly
    """
    petstore_expanded_spec = OpenAPI(URLBASE, petstore_expanded)

    assert "/pets" in petstore_expanded_spec.paths._paths
    assert "/pets/{id}" in petstore_expanded_spec.paths._paths
    assert len(petstore_expanded_spec.paths._paths) == 2


def test_operations_exist(petstore_expanded):
    """
    Tests that methods are populated as expected in paths
    """

    petstore_expanded_spec = OpenAPI(URLBASE, petstore_expanded)

    pets_path = petstore_expanded_spec.paths["/pets"]
    assert pets_path.get is not None
    assert pets_path.post is not None
    assert pets_path.put is None
    assert pets_path.delete is None

    pets_id_path = petstore_expanded_spec.paths["/pets/{id}"]
    assert pets_id_path.get is not None
    assert pets_id_path.post is None
    assert pets_id_path.put is None
    assert pets_id_path.delete is not None

    for operation in petstore_expanded_spec._:
        continue


def test_operation_populated(openapi_version, petstore_expanded):
    """
    Tests that operations are populated as expected
    """
    petstore_expanded_spec = OpenAPI(URLBASE, petstore_expanded)

    op = petstore_expanded_spec.paths["/pets"].get

    # check description and metadata populated correctly
    assert op.operationId == "findPets"
    assert op.description.startswith("Returns all pets from the system")
    assert op.summary is None

    # check parameters populated correctly
    assert len(op.parameters) == 2

    param1 = op.parameters[0]
    assert param1.name == "tags"
    assert param1.in_ == "query"
    assert param1.description == "tags to filter by"
    assert not param1.required
    assert param1.style == "form"
    assert param1.schema_ is not None
    assert param1.schema_.type == "array"
    assert param1.schema_.items.type == "string"

    param2 = op.parameters[1]
    assert param2.name == "limit"
    assert param2.in_ == "query"
    assert param2.description == "maximum number of results to return"
    assert not param2.required
    assert param2.schema_ is not None
    assert param2.schema_.type == "integer"
    assert param2.schema_.format == "int32"

    # check that responses populated correctly
    assert "200" in op.responses
    assert "default" in op.responses
    assert len(op.responses) == 2

    resp1 = op.responses["200"]
    assert resp1.description == "pet response"
    assert len(resp1.content) == 1
    assert "application/json" in resp1.content
    con1 = resp1.content["application/json"]
    assert con1.schema_ is not None
    assert con1.schema_.type == "array"
    # we're not going to test that the ref resolved correctly here - that's a separate test
    assert type(con1.schema_.items._target) is openapi_version.schema

    resp2 = op.responses["default"]
    assert resp2.description == "unexpected error"
    assert len(resp2.content) == 1
    assert "application/json" in resp2.content
    con2 = resp2.content["application/json"]
    assert con2.schema_ is not None
    # again, test ref resolution elsewhere
    assert type(con2.schema_._target) is openapi_version.schema


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_security(httpx2_mock, with_paths_security):
    api = OpenAPI(URLBASE, with_paths_security, session_factory=httpx2.Client, use_operation_tags=False)
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="user")

    auth = str(uuid.uuid4())

    for i in api.paths.values():
        if not i.post or not i.post.security:
            continue
        s = i.post.security[0]
        #        assert type(s.name) == str
        #        assert type(s.types) == list
        break
    else:
        assert False

    with pytest.raises(ValueError, match=r"does not accept security schemes \['xAuth'\]"):
        api.authenticate(xAuth=auth)
        api._.api_v1_auth_login_info(data={}, parameters={})

    # global security
    api.authenticate(None, cookieAuth=auth)
    api._.api_v1_auth_login_info(data={}, parameters={})
    request = httpx2_mock.get_requests()[-1]

    # path
    api.authenticate(None, tokenAuth=auth)
    api._.api_v1_auth_login_create(data={}, parameters={})
    request = httpx2_mock.get_requests()[-1]
    assert request.headers["Authorization"] == auth

    api.authenticate(None, paramAuth=auth)
    api._.api_v1_auth_login_create(data={}, parameters={})
    request = httpx2_mock.get_requests()[-1]
    assert yarl.URL(str(request.url)).query["auth"] == auth

    api.authenticate(None, cookieAuth=auth)
    api._.api_v1_auth_login_create(data={}, parameters={})
    request = httpx2_mock.get_requests()[-1]
    assert request.headers["Cookie"] == f"Session={auth}"

    api.authenticate(None, basicAuth=(auth, auth))
    api._.api_v1_auth_login_create(data={}, parameters={})
    request = httpx2_mock.get_requests()[-1]
    assert request.headers["Authorization"].split(" ")[1] == base64.b64encode((auth + ":" + auth).encode()).decode()

    api.authenticate(None, bearerAuth=auth)
    api._.api_v1_auth_login_create(data={}, parameters={})
    request = httpx2_mock.get_requests()[-1]
    assert request.headers["Authorization"] == f"Bearer {auth}"

    # null session - via empty Operation Security
    api.authenticate(None)
    r = api._.api_v1_auth_login_null()
    request = httpx2_mock.get_requests()[-1]


def test_paths_security_digest(httpx2_mock, with_paths_security):
    api = OpenAPI(URLBASE, with_paths_security, session_factory=httpx2.Client, use_operation_tags=False)
    auth = str(uuid.uuid4())
    httpx2_mock.add_response(
        status_code=401,
        headers={
            "WWW-Authenticate": """Digest realm="testrealm@host.com",qop="auth,auth-int",nonce="dcd98b7102dd2f0e8b11d0f600bfb0c093",opaque="5ccc069c403ebaf9f0171e9517f40e41" """
        },
    )
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="user")

    api.authenticate(None, digestAuth=(auth, auth))
    api._.api_v1_auth_login_create(data={}, parameters={})
    request = httpx2_mock.get_requests()[-1]

    reg = re.compile(r'([^\s,]+) ?[=] ?"?([^\s,"]+)"?')
    v = dict(reg.findall(request.headers["Authorization"]))
    assert v["username"] == auth


def test_paths_security_http_unsupported(with_paths_security):
    dd = copy.deepcopy(with_paths_security)
    dd["components"]["securitySchemes"]["bearerAuth"]["scheme"] = "hoba"
    api = OpenAPI(URLBASE, dd, session_factory=httpx2.Client, use_operation_tags=False)
    api.authenticate(bearerAuth="secret")
    with pytest.raises(ValueError, match="http/hoba is not supported"):
        api._.api_v1_auth_login_create(data={})


def test_paths_security_combined(httpx2_mock, with_paths_security):
    api = OpenAPI(URLBASE, with_paths_security, session_factory=httpx2.Client, use_operation_tags=False)
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="user")

    auth = str(uuid.uuid4())

    # combined
    api.authenticate(user="test")
    with pytest.raises(ValueError, match="No security requirement satisfied"):
        r = api._.api_v1_auth_login_combined(data={}, parameters={})

    api.authenticate(user="theuser", token="thetoken")
    r = api._.api_v1_auth_login_combined(data={}, parameters={})

    # None removes a single credential
    api.authenticate(token=None)
    with pytest.raises(ValueError, match="No security requirement satisfied .* given {user}"):
        r = api._.api_v1_auth_login_combined(data={}, parameters={})

    api.authenticate(None)
    with pytest.raises(ValueError, match="No security requirement satisfied"):
        r = api._.api_v1_auth_login_combined(data={}, parameters={})


def test_paths_parameters(httpx2_mock, with_paths_parameters):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="test")
    api = OpenAPI(URLBASE, with_paths_parameters, session_factory=httpx2.Client)

    with pytest.raises(
        ValueError, match=r"Required Parameter \['Cookie', 'Header', 'Path', 'Query'\] missing \(provided \[\]\)"
    ):
        api._.getTest(data={}, parameters={})

    Header = [i**i for i in range(3)]
    api._.getTest(data={}, parameters={"Cookie": "Cookie", "Path": "Path", "Header": Header, "Query": "Query"})
    request = httpx2_mock.get_requests()[-1]

    assert request.headers["Header"] == ",".join(map(str, Header))
    assert request.headers["Cookie"] == "Cookie=Cookie"
    assert pathlib.Path(request.url.path).name == "Path"
    assert yarl.URL(str(request.url)).query["Query"] == "Query"

    with pytest.raises(
        ValueError, match=r"Parameter \['Invalid'\] unknown \(accepted \['Cookie', 'Header', 'Path', 'Query'\]\)"
    ):
        api._.getTest(
            data={},
            parameters={"Cookie": "Cookie", "Path": "Path", "Header": Header, "Query": "Query", "Invalid": "yes"},
        )


def test_paths_parameters_invalid(with_paths_parameters_invalid):
    with pytest.raises(OperationParameterValidationError, match=r"Parameter names are invalid: \[\'\', \'Path:\'\]"):
        OpenAPI(URLBASE, with_paths_parameters_invalid, session_factory=httpx2.Client)


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_parameters_oneOf(httpx2_mock, with_paths_parameters_oneOf):
    api = OpenAPI(URLBASE, with_paths_parameters_oneOf, session_factory=httpx2.Client)
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="test")
    api._.getTest(parameters={"nullable_array": ["x", "1"]})
    api._.getTest(parameters={"nullable_array": None})
    import pydantic

    with pytest.raises(pydantic.ValidationError):
        api._.getTest(parameters={"nullable_array": "x"})
    with pytest.raises(pydantic.ValidationError):
        api._.getTest(parameters={"nullable_array": 1})
    with pytest.raises(pydantic.ValidationError):
        api._.getTest(parameters={"nullable_array": {"a": "A"}})

    api._.getTest(parameters={"nullable_object": {"a": "A"}})
    api._.getTest(parameters={"nullable_object": None})
    with pytest.raises(pydantic.ValidationError):
        api._.getTest(parameters={"nullable_object": "x"})
    with pytest.raises(pydantic.ValidationError):
        api._.getTest(parameters={"nullable_object": 1})
    with pytest.raises(pydantic.ValidationError):
        api._.getTest(parameters={"nullable_object": ["x"]})


def test_paths_parameter_missing(with_paths_parameter_missing):
    with pytest.raises(OperationParameterValidationError, match="Parameter name not found in parameters: missing"):
        OpenAPI(URLBASE, with_paths_parameter_missing, session_factory=httpx2.Client)


def test_paths_parameter_default(httpx2_mock, with_paths_parameter_default):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="default")
    api = OpenAPI(URLBASE, with_paths_parameter_default, session_factory=httpx2.Client)
    api._.default()
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))
    assert u.parts[2] == "op"
    assert u.parts[3] == "path"
    assert request.headers["Cookie"] == "debug=1"  # operation level overrides path level


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_parameter_path_escaped(httpx2_mock, with_paths_parameter_default):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="default")
    api = OpenAPI(URLBASE, with_paths_parameter_default, session_factory=httpx2.Client)
    for path, raw in [("..", "%2E%2E"), ("../../admin", "..%2F..%2Fadmin"), ("a/b?c#d %", "a%2Fb%3Fc%23d%20%25")]:
        api._.default(parameters={"path": path})
        assert httpx2_mock.get_requests()[-1].url.raw_path == f"/api/{raw}/path".encode()


@pytest.mark.parametrize(
    "style, explode, schema, value, expected",
    [
        ("matrix", False, {"type": "string"}, "x;role=admin", ";id=x%3Brole%3Dadmin"),
        ("simple", False, {"type": "array", "items": {"type": "string"}}, ["a,b", "c"], "a%2Cb,c"),
        ("simple", True, {"type": "object", "properties": {"k": {"type": "string"}}}, {"k": "v,w=x"}, "k=v%2Cw%3Dx"),
    ],
)
def test_paths_parameter_path_escaped_delimiters(style, explode, schema, value, expected):
    from aiopenapi3.v30.parameter import Parameter

    p = Parameter.model_validate(
        {"name": "id", "in": "path", "required": True, "style": style, "explode": explode, "schema": schema}
    )
    assert p._encode("id", value) == {"id": expected}


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_parameter_format(httpx2_mock, with_paths_parameter_format):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="test")
    api = OpenAPI(URLBASE, with_paths_parameter_format, session_factory=httpx2.Client)

    # using values from
    # https://spec.openapis.org/oas/v3.1.0#style-examples

    parameters = {
        "array": ["blue", "black", "brown"],
        "string": "blue",
        "empty": None,
        "object": {"R": 100, "G": 200, "B": 150},
        "boolean": False,
        "integer": 100,
        "number": 2**78 * 1.1,
    }

    ne = parameters.copy()
    del ne["empty"]
    r = api._.FormQuery(parameters=parameters)
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))
    assert u.query["string"] == "blue"
    assert u.query["array"] == ",".join(parameters["array"])
    assert u.query["object"] == "R,100,G,200,B,150"
    assert u.query["empty"] == ""

    r = api._.FormExplodeQuery(parameters=parameters)
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))
    assert u.query["string"] == "blue"
    assert u.query.getall("array") == parameters["array"]
    assert u.query["R"] == "100" and u.query["G"] == "200" and u.query["B"] == "150"

    #    r = api._.LabelPath(parameters=parameters)
    r = api.createRequest("LabelPath")
    r._prepare(None, parameters)
    assert (
        r.req.url == "/label/query/.blue/.blue.black.brown/.R.100.G.200.B.150/%2E/.false/.100/.3.3245460039402305e+23"
    )
    v = r.request(parameters=parameters)
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))
    assert u.parts[4] == ".blue"
    assert u.parts[5] == ".blue.black.brown"
    assert u.parts[6] == ".R.100.G.200.B.150"
    # assert u.parts[7] == ""  # . is scrubbed as path self

    r = api._.LabelExplodePath(parameters=parameters)
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))
    assert u.parts[4] == ".blue"
    assert u.parts[5] == ".blue.black.brown"
    assert u.parts[6] == ".R=100.G=200.B=150"
    assert u.parts[7] == ".false"
    assert u.parts[8] == ".100"
    assert u.parts[9] == ".3.3245460039402305e+23"

    r = api._.deepObjectExplodeQuery(parameters={"object": parameters["object"]})
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))
    assert u.query["object[R]"] == "100" and u.query["object[G]"] == "200" and u.query["object[B]"] == "150"

    # Matrjoschka
    Matrjoschka = api.components.schemas["Matrjoschka"].get_type()
    o = None
    depth = 3
    for i in range(1, depth + 1):
        o = Matrjoschka(size=i, inner=o)

    for data in [o, o.model_dump()]:
        # {"size": 3, "inner": {"size": 2, "inner": {"size": 1, "inner": {}}}}
        r = api._.deepObjectNestedExplodeQuery(parameters={"object": data})
        request = httpx2_mock.get_requests()[-1]
        u = yarl.URL(str(request.url))
        expected = {f"object{''.join('[inner]' for _ in range(x))}[size]": depth - x for x in range(depth)}
        # 'object[size]=3&object[inner][size]=2&object[inner][inner][size]=1'
        assert all(u.query[k] == str(v) for k, v in expected.items())

    r = api._.DelimitedQuery(parameters={"pipe": ["a", "b"], "space": ["1", "2"], "object": parameters["object"]})
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))
    assert u.query["pipe"] == "a|b"
    assert u.query["space"] == "1 2"
    assert u.query["object"] == "R 100 G 200 B 150"

    r = api._.matrixPath(parameters=parameters)
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))

    assert u.parts[4] == ";string=blue"
    assert u.parts[5] == ";array=blue,black,brown"
    assert u.parts[6] == ";object=R,100,G,200,B,150"
    assert u.parts[7] == ";empty"
    assert u.parts[8] == ";boolean=false"
    assert u.parts[9] == ";integer=100"
    assert u.parts[10] == ";number=3.3245460039402305e+23"

    r = api._.simpleHeader(parameters=ne)
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))

    assert request.headers.get("string") == "blue"
    assert request.headers.get("array") == "blue,black,brown"
    assert request.headers.get("object") == "R,100,G,200,B,150"
    assert request.headers.get("boolean") == "false"
    assert request.headers.get("integer") == "100"
    assert request.headers.get("number") == "3.3245460039402305e+23"

    r = api._.simpleExplodePath(parameters=ne)
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))

    assert u.parts[5] == "blue"
    assert u.parts[6] == "blue,black,brown"
    assert u.parts[7] == "R=100,G=200,B=150"
    assert u.parts[8] == "false"
    assert u.parts[9] == "100"
    assert u.parts[10] == "3.3245460039402305e+23"


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_parameter_format_complex(httpx2_mock, with_paths_parameter_format_complex):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="test")

    api = OpenAPI(URLBASE, with_paths_parameter_format_complex, session_factory=httpx2.Client)
    r = api._.get()
    r = api._.get(parameters={"value": 5})
    assert r


@pytest.mark.parametrize(
    "in_, style, explode, expected",
    [
        ("path", "matrix", False, ";a=1,2"),
        ("path", "matrix", True, ";a=1;a=2"),
        ("path", "label", False, ".1.2"),
        ("query", "pipeDelimited", False, "1|2"),
    ],
)
def test_paths_parameter_format_array_items(in_, style, explode, expected):
    from aiopenapi3.v30.parameter import Parameter

    schema = {"type": "array", "items": {"type": "integer"}}
    p = Parameter.model_validate(
        {"name": "a", "in": in_, "required": True, "style": style, "explode": explode, "schema": schema}
    )
    assert p._encode("a", [1, 2]) == {"a": expected}


def test_paths_parameter_format_null(httpx2_mock, with_paths_parameter_format_null):
    httpx2_mock.add_response(status_code=204)
    api = OpenAPI(URLBASE, with_paths_parameter_format_null, session_factory=httpx2.Client)
    api._.a(parameters={"X-Null": None, "q": None})
    request = httpx2_mock.get_requests()[-1]
    assert "X-Null" not in request.headers and request.url.query == b""


def test_paths_parameter_cookie_array():
    from aiopenapi3.v30.parameter import Parameter

    schema = {"type": "array", "items": {"type": "string"}}
    p = Parameter.model_validate({"name": "a", "in": "cookie", "explode": False, "schema": schema})
    assert p._encode("a", ["x", "y"]) == {"a": "x,y"}
    p = Parameter.model_validate({"name": "a", "in": "cookie", "schema": schema})
    with pytest.raises(NotImplementedError, match="cookie parameter a: arrays require explode: false"):
        p._encode("a", ["x", "y"])


@pytest.mark.parametrize("in_", ["query", "header", "cookie", "path"])
@pytest.mark.parametrize(
    "format_, value, expected",
    [
        ("date-time", datetime.datetime(2026, 12, 30, 12, tzinfo=datetime.UTC), "2026-12-30T12:00:00Z"),
        ("date", datetime.date(2026, 12, 30), "2026-12-30"),
        ("duration", datetime.timedelta(hours=1, minutes=30), "PT1H30M"),
        ("uuid", uuid.UUID(int=1), "00000000-0000-0000-0000-000000000001"),
        ("byte", "YWI=", "YWI="),
        ("time", datetime.time(12, 30, tzinfo=datetime.UTC), "12:30:00Z"),
        ("date-time-local", datetime.datetime(2026, 12, 30, 12), "2026-12-30T12:00:00"),
        ("time-local", datetime.time(12, 30), "12:30:00"),
    ],
)
def test_paths_parameter_format_string(in_, format_, value, expected):
    from aiopenapi3.v30.parameter import Parameter

    p = Parameter.model_validate(
        {"name": "a", "in": in_, "required": True, "schema": {"type": "string", "format": format_}}
    )
    if in_ == "path":
        expected = urllib.parse.quote(expected, safe="")
    assert p._encode("a", value) == {"a": expected}

    # members of objects too
    schema = {"type": "object", "properties": {"v": {"type": "string", "format": format_}}}
    p = Parameter.model_validate({"name": "a", "in": in_, "required": True, "explode": False, "schema": schema})
    assert p._encode("a", {"v": value}) == {"a": f"v,{expected}"}


def test_paths_parameter_format_binary(httpx2_mock, with_paths_parameter_format_binary):
    httpx2_mock.add_response(status_code=204)
    api = OpenAPI(URLBASE, with_paths_parameter_format_binary, session_factory=httpx2.Client)
    api._.path(parameters={"p": b"\xff\x00", "a": [b"\xff", b"b"]})
    assert httpx2_mock.get_requests()[-1].url.raw_path == b"/api/path/%FF%00/%FF,b"

    # a str is bytes after validation as well
    for name, location in (("q", "query"), ("h", "header"), ("c", "cookie"), ("qa", "query")):
        for value in (b"ab", "ab"):
            with pytest.raises(NotImplementedError, match=f"^{location} parameter {name}: format: binary is supported"):
                api._.other(parameters={name: [value] if name == "qa" else value})


@pytest.mark.parametrize("explode, expected", [(False, ";color=R,100,G,200"), (True, ";R=100;G=200")])
def test_paths_parameter_matrix_object(explode, expected):
    from aiopenapi3.v30.parameter import Parameter

    schema = {"type": "object", "properties": {"R": {"type": "integer"}, "G": {"type": "integer"}}}
    p = Parameter.model_validate(
        {"name": "color", "in": "path", "required": True, "style": "matrix", "explode": explode, "schema": schema}
    )
    assert p._encode("color", {"R": 100, "G": 200}) == {"color": expected}


@pytest.mark.parametrize("explode", [None, False, True])
def test_paths_parameter_deep_object(explode):
    from aiopenapi3.v30.parameter import Parameter

    schema = {"type": "object", "properties": {"R": {"type": "integer"}, "G": {"type": "integer"}}}
    parameter = {"name": "color", "in": "query", "style": "deepObject", "schema": schema}
    if explode is not None:
        parameter["explode"] = explode
    p = Parameter.model_validate(parameter)
    assert p._encode("color", {"R": 100, "G": 200}) == {"color[R]": 100, "color[G]": 200}


def test_paths_parameter_deep_object_unset():
    from aiopenapi3.v30.parameter import Parameter

    schema = {"type": "object", "properties": {"R": {"type": "integer"}, "G": {"type": "integer", "default": 0}}}
    p = Parameter.model_validate({"name": "color", "in": "query", "style": "deepObject", "schema": schema})
    assert p._encode("color", {"R": 100}) == {"color[R]": 100}


@pytest.mark.parametrize("explode, expected", [(False, "R,100,G,200"), (True, "R=100,G=200")])
def test_paths_parameter_header_object(explode, expected):
    from aiopenapi3.v30.parameter import Parameter

    schema = {"type": "object", "properties": {"R": {"type": "integer"}, "G": {"type": "integer"}}}
    p = Parameter.model_validate({"name": "X-Color", "in": "header", "explode": explode, "schema": schema})
    assert p._encode("X-Color", {"R": 100, "G": 200}) == {"X-Color": expected}


@pytest.mark.parametrize(
    "in_, style, explode, array, object_",
    [
        ("query", "form", False, "true,", "b,true,n,"),
        ("query", "pipeDelimited", False, "true|", "b|true|n|"),
        ("header", "simple", False, "true,", "b,true,n,"),
        ("header", "simple", True, "true,", "b=true,n="),
        ("path", "matrix", False, ";a=true,", ";a=b,true,n,"),
        ("path", "label", False, ".true.", ".b.true.n."),
    ],
)
def test_paths_parameter_boolean_null(in_, style, explode, array, object_):
    from aiopenapi3.v30.parameter import Parameter

    members = {"b": {"type": "boolean"}, "n": {"type": "string", "nullable": True}}
    for schema, value, expected in (
        ({"type": "array", "items": {"type": "boolean", "nullable": True}}, [True, None], array),
        ({"type": "object", "properties": members}, {"b": True, "n": None}, object_),
    ):
        parameter = {"name": "a", "in": in_, "style": style, "explode": explode, "required": True, "schema": schema}
        assert Parameter.model_validate(parameter)._encode("a", value) == {"a": expected}


def test_paths_parameter_deep_object_type(openapi_version, with_paths_parameter_deep_object_type):
    OpenAPI(URLBASE, with_paths_parameter_deep_object_type)

    # another type, behind a reference - rejected once it is resolved
    schemas = [{"type": "array", "items": {"type": "integer"}}]
    if openapi_version.minor >= 1:
        schemas.append({"type": ["array", "null"], "items": {"type": "integer"}})
    for schema in schemas:
        spec = copy.deepcopy(with_paths_parameter_deep_object_type)
        spec["components"]["schemas"]["Color"] = schema
        with pytest.raises(OperationParameterValidationError, match="Parameter color: deepObject requires an object"):
            OpenAPI(URLBASE, spec)

    # a reference to another kind of object
    spec = copy.deepcopy(with_paths_parameter_deep_object_type)
    spec["components"]["schemas"]["Color"] = {"$ref": "#/paths/~1color/get/responses/204"}
    with pytest.raises(TypeError, match="#/paths/~1color/get/responses/204: Response, not SchemaBase"):
        OpenAPI(URLBASE, spec)

    # a reference to itself
    spec = copy.deepcopy(with_paths_parameter_deep_object_type)
    spec["components"]["schemas"]["Color"] = {"$ref": "#/components/schemas/Color"}
    with pytest.raises(ReferenceResolutionError, match="#/components/schemas/Color: leads back to itself"):
        OpenAPI(URLBASE, spec)


def test_paths_parameter_cookie_form(httpx2_mock, with_paths_parameter_cookie_form):
    httpx2_mock.add_response(status_code=204)
    api = OpenAPI(URLBASE, with_paths_parameter_cookie_form, session_factory=httpx2.Client)
    api._.cookie(parameters={"object": {"s": "x", "i": 150, "b": True, "n": None}})
    cookies = httpx2_mock.get_requests()[-1].headers["Cookie"].split("; ")
    assert sorted(cookies) == ["b=true", "i=150", "n=", "s=x"]


def test_paths_parameter_cookie_style(httpx2_mock, with_paths_parameter_cookie_style):
    httpx2_mock.add_response(status_code=204)
    api = OpenAPI(URLBASE, with_paths_parameter_cookie_style, session_factory=httpx2.Client)
    parameters = {"string": "blue", "array": ["blue", "black"], "object": {"R": 100, "G": 200}, "exploded": {"B": 150}}
    api._.cookie(parameters=parameters)
    cookies = httpx2_mock.get_requests()[-1].headers["Cookie"].split("; ")
    assert sorted(cookies) == ["B=150", "array=blue,black", "object=R,100,G,200", "string=blue"]


def test_paths_parameter_content(httpx2_mock, with_paths_parameter_content):
    httpx2_mock.add_response(status_code=204)
    api = OpenAPI(URLBASE, with_paths_parameter_content, session_factory=httpx2.Client)
    point = {"lat": 10, "long": 60}
    api._.content(parameters={"q": point, "X-Point": point, "c": point, "p": point})

    request = httpx2_mock.get_requests()[-1]
    document = '{"lat":10,"long":60}'
    assert request.url.params["q"] == document
    assert request.headers["X-Point"] == document
    assert request.headers["Cookie"] == f"c={document}"
    assert request.url.raw_path.decode().partition("?")[0] == "/api/content/" + urllib.parse.quote(document, safe="")


def test_paths_requestbody_invalid(petstore_expanded):
    api = OpenAPI(URLBASE, petstore_expanded, session_factory=httpx2.Client)
    with pytest.raises(ValueError, match="Request Body is required but none was provided."):
        api._.addPet()
    with pytest.raises(TypeError):
        api._.addPet(data="pet")


def test_paths_args(petstore_expanded):
    api = OpenAPI(URLBASE, petstore_expanded, session_factory=httpx2.Client)
    assert api._.findPets.data is None and api._.findPets.args()["data"] is None
    assert api._.addPet.args()["data"] is api._.addPet.data is not None
    assert api._.findPets.return_value(404) is None


def test_paths_response_header(httpx2_mock, with_paths_response_header):
    httpx2_mock.add_response(
        headers={"Content-Type": "application/json", "X-required": "1", "X-optional": "1,2,3"}, json="get"
    )

    api = OpenAPI(URLBASE, with_paths_response_header, session_factory=httpx2.Client)
    h, _b = api._.get(return_headers=True)
    request = httpx2_mock.get_requests()[-1]

    assert isinstance(h["X-required"], str)
    o = h["X-optional"]
    assert isinstance(o, list) and len(o) == 3 and isinstance(o[0], str) and o[-1] == "3"

    with pytest.raises(HeadersMissingError) as e:
        httpx2_mock.add_response(headers={"Content-Type": "application/json", "X-optional": "1,2,3"}, json="get")
        _h, _b = api._.get(return_headers=True)
    assert list(e.value.missing.keys()) == ["x-required"]

    httpx2_mock.add_response(headers={"Content-Type": "application/json", "X-object": "A,1,B,2,C,3"}, json="types")
    h, _b = api._.types(return_headers=True)
    assert h["X-object"].A == 1
    assert h["X-object"].B == "2"

    httpx2_mock.add_response(
        headers={"Content-Type": "application/json", "X-object": "A,1,B,2", "X-exploded": "A=1,B=2"}, json="types"
    )
    h, _b = api._.types(return_headers=True)
    assert h["X-exploded"].A == 1
    assert h["X-exploded"].B == "2"


def test_paths_response_header_content(httpx2_mock, with_paths_response_header_content):
    httpx2_mock.add_response(headers={"X-Count": "5", "X-Object": '{"a": "b,c"}'})
    api = OpenAPI(URLBASE, with_paths_response_header_content, session_factory=httpx2.Client)
    h, _b = api._.content(return_headers=True)
    assert h["X-Count"] == 5
    assert h["X-Object"].a == "b,c"


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_response_content_empty(httpx2_mock, with_paths_response_content_empty_vXX):
    httpx2_mock.add_response(status_code=200)
    api = OpenAPI(URLBASE, with_paths_response_content_empty_vXX, session_factory=httpx2.Client)
    h, b = api._.empty(return_headers=True)
    assert b is None and h == {}

    httpx2_mock.add_response(status_code=200, headers={"X-required": "1"})
    h, b = api._.headers(return_headers=True)
    assert b is None and h["X-required"] == "1"


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_response_content_type_octet(httpx2_mock, with_paths_response_content_type_octet):
    CONTENT = b"\x00\x11"
    httpx2_mock.add_response(headers={"Content-Type": "application/octet-stream", "X-required": "1"}, content=CONTENT)
    api = OpenAPI(URLBASE, with_paths_response_content_type_octet, session_factory=httpx2.Client)
    headers, data = api._.header(return_headers=True)
    assert isinstance(headers["X-required"], str)
    assert data == CONTENT
    request = httpx2_mock.get_requests()[-1]

    data = api._.octet()
    assert data == CONTENT
    request = httpx2_mock.get_requests()[-1]


def test_paths_response_reference_chain(httpx2_mock, with_paths_response_reference_chain):
    httpx2_mock.add_response(json={"R": 1})
    api = OpenAPI(URLBASE, with_paths_response_reference_chain, session_factory=httpx2.Client)
    assert api._.color().R == 1

    # a reference to another kind of object
    spec = copy.deepcopy(with_paths_response_reference_chain)
    spec["components"]["responses"]["color"] = {"$ref": "#/components/schemas/Color"}
    with pytest.raises(TypeError, match=r"schemas\.Schema'> at /color"):
        OpenAPI(URLBASE, spec)

    # a reference to itself
    spec = copy.deepcopy(with_paths_response_reference_chain)
    spec["components"]["responses"]["color"] = {"$ref": "#/components/responses/color"}
    with pytest.raises(ReferenceResolutionError, match="#/components/responses/color: leads back to itself"):
        OpenAPI(URLBASE, spec)


def test_paths_pathitem_reference_chain(httpx2_mock, with_paths_pathitem_reference_chain):
    httpx2_mock.add_response(json="a")
    httpx2_mock.add_response(json="b")
    resolved = []

    class Resolved(Init):
        def resolved(self, ctx):
            resolved.extend(ctx.resolved)
            return ctx

    api = OpenAPI(URLBASE, with_paths_pathitem_reference_chain, session_factory=httpx2.Client, plugins=[Resolved()])
    assert list(api._) == ["a", "b"]
    # the Schemas of their operations are collected as those of other operations
    schema = api._.a.operation.parameters[0].schema_
    assert any(i is schema for i in resolved)
    assert api._.a() == "a"
    assert api.createRequest(("/b", "get"))() == "b"


def test_paths_response_schema_missing(httpx2_mock, petstore_expanded):
    from aiopenapi3 import ResponseSchemaError

    dd = copy.deepcopy(petstore_expanded)
    dd["paths"]["/pets"]["get"]["responses"]["200"]["content"]["application/json"] = {}
    httpx2_mock.add_response(json="ok")
    api = OpenAPI("/", dd, session_factory=httpx2.Client)
    with pytest.raises(ResponseSchemaError):
        api._.findPets()


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_tags(httpx2_mock, with_paths_tags):
    import copy

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="list")
    api = OpenAPI(URLBASE, with_paths_tags, session_factory=httpx2.Client, use_operation_tags=True)
    b = api._.users.list()
    assert api.createRequest("users.list")() == "list"
    r = frozenset(api._)
    assert frozenset(["items.list", "objects.list", "users.list"]) == r

    with pytest.raises(OperationIdDuplicationError, match="list"):
        OpenAPI(URLBASE, with_paths_tags, session_factory=httpx2.Client, use_operation_tags=False)

    spec = copy.deepcopy(with_paths_tags)
    spec["paths"]["/item/"]["get"]["tags"] = ["users"]
    with pytest.raises(OperationIdDuplicationError, match="list"):
        OpenAPI(URLBASE, spec, session_factory=httpx2.Client, use_operation_tags=True)

    for k in ("/user/", "/item/"):
        spec["paths"][k]["get"]["operationId"] = f"list{k[1:-1]}"

    api = OpenAPI(URLBASE, spec, session_factory=httpx2.Client, use_operation_tags=False)
    api._.listuser()
    r = frozenset(api._)
    assert frozenset(["listuser", "listitem"]) == r


def test_paths_response_status_pattern_default(httpx2_mock, with_paths_response_status_pattern_default):
    api = OpenAPI("/", with_paths_response_status_pattern_default, session_factory=httpx2.Client)
    api.raise_on_http_status = []

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=201, json="created")
    r = api._.test()
    assert r == "created"

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=200, json="good")
    r = api._.test()
    assert r == "good"

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=500, json="bad")
    r = api._.test()
    assert r == "bad"

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=100, json="unknown")
    r = api._.test()
    assert r == "unknown"

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=500, json="notbad")
    from aiopenapi3.errors import ResponseSchemaError

    with pytest.raises(ResponseSchemaError):
        api._.test()


def test_paths_response_error(mocker, httpx2_mock, with_paths_response_error_vXX):
    from aiopenapi3 import ContentTypeError, HTTPStatusError, ResponseDecodingError, ResponseSchemaError

    api = OpenAPI("/", with_paths_response_error_vXX, session_factory=httpx2.Client)

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=200, json="ok")
    r = api._.test()
    assert r == "ok"

    httpx2_mock.add_response(headers={"Content-Type": "text/html"}, status_code=200, json="ok")
    with pytest.raises(ContentTypeError):
        api._.test()

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=201, json="ok")
    with pytest.raises(HTTPStatusError):
        api._.test()

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=200, content="'")
    with pytest.raises(ResponseDecodingError):
        api._.test()

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=200, json="fail")
    with pytest.raises(ResponseSchemaError):
        api._.test()

    httpx2_mock.add_response(
        headers={"Content-Type": "application/json", "X-required": "1"}, status_code=437, json="ok"
    )
    with pytest.raises(HTTPClientError):
        api._.test()

    httpx2_mock.add_response(
        headers={"Content-Type": "application/json", "X-required": "1"}, status_code=537, json="ok"
    )
    with pytest.raises(HTTPServerError):
        api._.test()

    httpx2_mock.add_response(
        headers={"Content-Type": "application/json", "X-required": "1"}, status_code=437, json="ok"
    )
    mocker.patch.object(api, "raise_on_http_status", return_value=[], autospec=True)
    api._.test()


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_request_calling(httpx2_mock, with_paths_response_status_pattern_default):
    api = OpenAPI("/", with_paths_response_status_pattern_default, session_factory=httpx2.Client)

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=201, json="created")
    r = api._.test()
    assert r == "created"

    req = api.createRequest("test")
    operationId, path, method = req.operation.operationId, req.path, req.method
    r = req()
    assert r == "created"

    req = api.createRequest((path, method))
    r = req.request()
    assert r.data == "created"

    req = api._[operationId]
    r = req()
    assert r == "created"

    req = api._[(path, method)]
    r = req()
    assert r == "created"


def test_paths_servers(httpx2_mock, with_paths_servers):
    api = OpenAPI("/", with_paths_servers, session_factory=httpx2.Client)
    assert api.url.host == "servers"

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=200, json="'ok'")
    r = api._.servers()
    request = httpx2_mock.get_requests()[-1]
    assert request.url.host == "servers"

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=204)
    r = api._.path()
    request = httpx2_mock.get_requests()[-1]
    assert request.url.host == "path"

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=200, json="'ok'")
    r = api._.operation()
    request = httpx2_mock.get_requests()[-1]
    assert request.url.host == "operation"


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_server_variables(httpx2_mock, with_paths_server_variables):
    api = OpenAPI("http://example/openapi.yaml", with_paths_server_variables, session_factory=httpx2.Client)
    assert api.url.host == "default"

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=200, json="'ok'")
    r = api._.servers()
    request = httpx2_mock.get_requests()[-1]
    assert request.url.host == "default"

    api._server_variables = {"host": "defined"}
    r = api._.servers()
    request = httpx2_mock.get_requests()[-1]
    assert request.url.host == "defined"

    api._server_variables = {"host": "defoned"}
    with pytest.raises(ValueError, match="Server Variable host value defoned not allowed"):
        api._.servers()

    api._server_variables = {}

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=204)
    r = api._.path()
    request = httpx2_mock.get_requests()[-1]
    assert request.url.host == "example" and request.url.path == "/v1/defined"

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=200, json="'ok'")
    r = api._.operation()
    request = httpx2_mock.get_requests()[-1]
    assert request.url.host == "operation" and request.url.path == "/v3/defined"


def test_paths_server_variables_missing(with_paths_server_variables):
    dd = copy.deepcopy(with_paths_server_variables)
    dd["servers"][0]["url"] = "https://{missing}/test"
    with pytest.raises(ValueError, match=r"Missing Server Variables \[\'missing\'\]"):
        OpenAPI("http://example/openapi.yaml", dd, session_factory=httpx2.Client)


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_parameter_querystring(httpx2_mock, with_paths_parameter_querystring):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=204)
    api = OpenAPI("/", with_paths_parameter_querystring, session_factory=httpx2.Client)

    def querymatch(a, b):
        assert dict(yarl.URL(f"http://example.org/?{a}").query) == dict(yarl.URL(f"http://example.org/?{b}").query)
        return True

    # qs0
    param = api._.qs0.parameters[0]._target
    t = param.content["application/x-www-form-urlencoded"].schema_.get_type()
    ex = param.examples["spacesAndPluses"]
    obj = t.model_validate(ex.dataValue)
    api._.qs0(parameters={"qs0": obj})
    req = httpx2_mock.get_requests()[-1]
    assert querymatch(req.url.query.decode(), ex.serializedValue)

    # json
    param = api._.json.parameters[0]._target
    t = param.content["application/json"].schema_.get_type()
    ex = param.examples["TwoNoFlag"]
    obj = t.model_validate(ex.dataValue)
    api._.json(parameters={"json": obj})
    req = httpx2_mock.get_requests()[-1]
    assert querymatch(req.url.query.decode(), ex.serializedValue)
    assert req.url.query.decode() == ex.serializedValue + "="

    # json, not a model
    api._.jsonarray(parameters={"jsonarray": ["a", "b c"]})
    req = httpx2_mock.get_requests()[-1]
    assert list(req.url.params.keys()) == ['["a","b c"]']

    # selector
    param = api._.selector.parameters[0]._target
    t = (c := param.content["application/jsonpath"]).schema_.get_type()
    ex = param.examples["Selector"]
    obj = t.model_validate_strings(c.example)
    api._.selector(parameters={"selector": obj})
    req = httpx2_mock.get_requests()[-1]
    assert querymatch(req.url.query.decode(), ex.serializedValue)
    assert req.url.query.decode() == ex.serializedValue + "="
