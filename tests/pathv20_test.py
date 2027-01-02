import copy
import datetime
import io
import urllib
import urllib.parse
import uuid
from pathlib import Path

import httpx2
import pytest
import python_multipart
import yarl
from httpx2._multipart import MultipartStream

from aiopenapi3 import FileSystemLoader, OpenAPI
from aiopenapi3.errors import HeadersMissingError
from aiopenapi3.plugin import Init

URLBASE = "/"


def test_paths_parameter_collection_default_v20(httpx2_mock, with_paths_parameter_format_string_v20):
    httpx2_mock.add_response(status_code=204)
    api = OpenAPI("https://example.org/", with_paths_parameter_format_string_v20, session_factory=httpx2.Client)
    api._.format(parameters={"p": "x", "a": ["x", "y"]})
    assert httpx2_mock.get_requests()[-1].url.params["a"] == "x,y"


@pytest.mark.parametrize(
    "format_, value, expected",
    [
        ("date-time", datetime.datetime(2026, 12, 30, 12, tzinfo=datetime.UTC), "2026-12-30T12:00:00Z"),
        ("date", datetime.date(2026, 12, 30), "2026-12-30"),
        ("uuid", uuid.UUID(int=1), "00000000-0000-0000-0000-000000000001"),
    ],
)
def test_paths_parameter_format_string_v20(
    httpx2_mock, with_paths_parameter_format_string_v20, format_, value, expected
):
    spec = copy.deepcopy(with_paths_parameter_format_string_v20)
    for parameter in spec["paths"]["/format/{p}"]["get"]["parameters"]:
        (parameter.get("items") or parameter)["format"] = format_

    httpx2_mock.add_response(status_code=204)
    api = OpenAPI("https://example.org/", spec, session_factory=httpx2.Client)
    api._.format(parameters={"p": value, "q": value, "h": value, "a": [value, value]})

    request = httpx2_mock.get_requests()[-1]
    assert request.url.raw_path.decode().partition("?")[0] == "/format/" + urllib.parse.quote(expected, safe="")
    assert request.url.params["q"] == expected
    assert request.headers["h"] == expected
    assert request.url.params["a"] == f"{expected},{expected}"


def test_paths_parameter_format_binary_v20(httpx2_mock, with_paths_parameter_format_string_v20):
    spec = copy.deepcopy(with_paths_parameter_format_string_v20)
    for parameter in spec["paths"]["/format/{p}"]["get"]["parameters"]:
        (parameter.get("items") or parameter)["format"] = "binary"

    httpx2_mock.add_response(status_code=204)
    api = OpenAPI("https://example.org/", spec, session_factory=httpx2.Client)
    api._.format(parameters={"p": b"\xff\x00"})
    assert httpx2_mock.get_requests()[-1].url.raw_path == b"/format/%FF%00"

    for name, location in (("q", "query"), ("h", "header"), ("a", "query")):
        with pytest.raises(NotImplementedError, match=f"^{location} parameter {name}: format: binary is supported"):
            api._.format(parameters={"p": b"x", name: [b"ab"] if name == "a" else b"ab"})


def test_paths_v20_parameter_reference(httpx2_mock, with_paths_parameter_reference_v20):
    httpx2_mock.add_response(status_code=204)
    api = OpenAPI("https://example.org/", with_paths_parameter_reference_v20, session_factory=httpx2.Client)
    assert [p.name for p in api._.a.parameters] == ["q"]
    api._.a(data={"x": 1}, parameters={"q": "v"})
    request = httpx2_mock.get_requests()[-1]
    assert request.url.query == b"q=v"
    assert request.content == b'{"x": 1}'


def test_paths_v20_args(with_paths_security_v20):
    api = OpenAPI(URLBASE, with_paths_security_v20, session_factory=httpx2.Client)
    args = api._.createUser.args()
    assert args["data"] is api._.createUser.data is not None
    assert [p.name for p in args["parameters"]] == [p.name for p in api._.createUser.operation.parameters]
    assert api._.listUsers.data is None
    assert api._.createUser.return_value(404) is None


def test_paths_v20_response_reference(httpx2_mock, with_paths_response_reference_v20):
    httpx2_mock.add_response(url="https://example.org/a", json="a")
    httpx2_mock.add_response(url="https://example.org/b", json="b")
    api = OpenAPI("https://example.org/", with_paths_response_reference_v20, session_factory=httpx2.Client)
    assert api._.a() == "a"
    httpx2_mock.add_response(url="https://example.org/a", status_code=201, json=1)
    assert api._.a() == 1
    # without operationId
    assert list(api._) == ["a"]
    assert api.createRequest(("/b", "get"))() == "b"

    # a reference to another kind of object
    spec = copy.deepcopy(with_paths_response_reference_v20)
    spec["definitions"] = {"S": {"type": "string"}}
    spec["paths"]["/a"]["get"]["responses"]["200"] = {"$ref": "#/definitions/S"}
    with pytest.raises(TypeError, match="#/definitions/S: Schema, not Response"):
        OpenAPI("https://example.org/", spec, session_factory=httpx2.Client)


def test_paths_v20_pathitem_reference(httpx2_mock, with_paths_pathitem_reference_v20):
    httpx2_mock.add_response(url="https://example.org/a", headers={"X-Rate": "5"}, json="a")
    resolved = []

    class Resolved(Init):
        def resolved(self, ctx):
            resolved.extend(ctx.resolved)
            return ctx

    api = OpenAPI(
        "https://example.org/",
        with_paths_pathitem_reference_v20,
        session_factory=httpx2.Client,
        loader=FileSystemLoader(Path("tests/fixtures")),
        plugins=[Resolved()],
    )
    headers, data = api._.a(return_headers=True)
    assert (data, headers["X-Rate"]) == ("a", 5)
    # the Schemas of its operations are collected as those of other operations
    schema = api._.a.operation.responses["200"].schema_
    assert any(i is schema for i in resolved)


def test_paths_security_v20_parse(with_paths_security_v20):
    api = OpenAPI(URLBASE, with_paths_security_v20)


def test_paths_security_v20_url(with_paths_security_v20):
    api = OpenAPI(URLBASE, with_paths_security_v20)
    assert str(api.url) == "https://api.example.com/v1"


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_security_v20_securityparameters(httpx2_mock, with_paths_security_v20):
    api = OpenAPI(URLBASE, with_paths_security_v20, session_factory=httpx2.Client)
    user = api._.createUser.return_value().get_type().model_construct(name="test", id=1)
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json=user.model_dump())

    auth = str(uuid.uuid4())

    with pytest.raises(ValueError, match=r"does not accept security schemes \['xAuth'\]"):
        api.authenticate(xAuth=auth)
        api._.createUser(data=user, parameters={})

    # global security
    api.authenticate(None, BasicAuth=(auth, auth))
    api._.getUser(data={}, parameters={"userId": 1})
    request = httpx2_mock.get_requests()[-1]

    # path
    api.authenticate(None, QueryAuth=auth)
    api._.createUser(data={}, parameters={})
    request = httpx2_mock.get_requests()[-1]
    assert request.url.params["auth"] == auth

    # header
    api.authenticate(None, HeaderAuth=f"Bearer {auth}")
    api._.createUser(data={}, parameters={})
    request = httpx2_mock.get_requests()[-1]
    assert request.headers["Authorization"] == f"Bearer {auth}"

    # null session
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json=[user.model_dump()])
    api.authenticate(None)
    api._.listUsers(data={}, parameters={})


def test_paths_security_v20_combined_securityparameters(httpx2_mock, with_paths_security_v20):
    api = OpenAPI(URLBASE, with_paths_security_v20, session_factory=httpx2.Client)
    user = api._.createUser.return_value().get_type().model_construct(name="test", id=1)
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="combined")

    api.authenticate(user="u")
    with pytest.raises(ValueError, match="No security requirement satisfied"):
        api._.combinedSecurity(data={}, parameters={})

    api.authenticate(user="u", token="t")
    api._.combinedSecurity(data={}, parameters={})

    api.authenticate(None)
    with pytest.raises(ValueError, match=r"No security requirement provided \(accepts {token and user}\)"):
        api._.combinedSecurity(data={}, parameters={})


def test_paths_security_v20_alternate_securityparameters(httpx2_mock, with_paths_security_v20):
    api = OpenAPI(URLBASE, with_paths_security_v20, session_factory=httpx2.Client)
    user = api._.createUser.return_value().get_type().model_construct(name="test", id=1)
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="alternate")

    api.authenticate(user="u")
    with pytest.raises(
        ValueError, match=r"No security requirement satisfied \(accepts {BasicAuth} or {token and user} given {user}\)"
    ):
        api._.alternateSecurity(data={}, parameters={})

    api.authenticate(user="u", token="t")
    api._.alternateSecurity(data={}, parameters={})

    api.authenticate(None)
    with pytest.raises(
        ValueError, match=r"No security requirement provided \(accepts {BasicAuth} or {token and user}\)"
    ):
        api._.alternateSecurity(data={}, parameters={})


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_security_v20_post_body(httpx2_mock, with_paths_security_v20):
    auth = str(uuid.uuid4())
    api = OpenAPI(URLBASE, with_paths_security_v20, session_factory=httpx2.Client)
    user = api._.createUser.return_value().get_type().model_construct(name="test", id=1)
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json=user.model_dump())

    api.authenticate(HeaderAuth=f"Bearer {auth}")
    with pytest.raises(ValueError, match="Request Body is required but none was provided."):
        api._.createUser(data=None, parameters={})
    api._.createUser(data={}, parameters={})
    api._.createUser(data=user, parameters={})
    with pytest.raises(TypeError):
        api._.createUser(data="user", parameters={})

    dd = copy.deepcopy(with_paths_security_v20)
    dd["consumes"] = ["application/xml"]
    api = OpenAPI(URLBASE, dd, session_factory=httpx2.Client)
    api.authenticate(HeaderAuth=f"Bearer {auth}")
    with pytest.raises(NotImplementedError, match="application/xml"):
        api._.createUser(data=user, parameters={})


@pytest.mark.asyncio(loop_scope="session")
async def test_paths_security_v20_async(httpx2_mock, with_paths_security_v20):
    api = OpenAPI(URLBASE, with_paths_security_v20, session_factory=httpx2.AsyncClient)
    api.authenticate(HeaderAuth="secret")
    httpx2_mock.add_response(json={"id": 1, "name": "test"})
    headers, user = await api._.createUser(data={}, parameters={}, return_headers=True)
    assert headers == {} and user.name == "test"
    assert httpx2_mock.get_requests()[-1].headers["Authorization"] == "secret"


def test_paths_security_v20_parameters(httpx2_mock, with_paths_security_v20):
    api = OpenAPI(URLBASE, with_paths_security_v20, session_factory=httpx2.Client)
    user = api._.createUser.return_value().get_type().model_construct(name="test", id=1)

    auth = str(uuid.uuid4())
    api.authenticate(BasicAuth=(auth, auth))

    with pytest.raises(ValueError, match=r"Required Parameter \['userId'\] missing \(provided \[\]\)"):
        api._.getUser(data={}, parameters={})

    with pytest.raises(ValueError, match=r"Parameter \['unknown'\] unknown \(accepted \['userId'\]\)"):
        api._.getUser(data={}, parameters={"userId": 1, "unknown": 1})

    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json=[user.model_dump()])
    api.authenticate(None)
    api._.listUsers(data={}, parameters={"inQuery": "Q", "inHeader": "H"})

    request = httpx2_mock.get_requests()[-1]
    assert request.headers["inHeader"] == "H"
    assert yarl.URL(str(request.url)).query["inQuery"] == "Q"


def test_paths_response_header_v20(httpx2_mock, with_paths_response_header_v20):
    httpx2_mock.add_response(
        headers={"Content-Type": "application/json", "X-required": "1", "X-optional": "1,2,3"}, json="get"
    )
    api = OpenAPI(URLBASE, with_paths_response_header_v20, session_factory=httpx2.Client)
    h, _b = api._.get(return_headers=True)
    request = httpx2_mock.get_requests()[-1]

    assert isinstance(h["X-required"], str)
    o = h["X-optional"]
    assert isinstance(o, list) and len(o) == 3 and isinstance(o[0], str) and o[-1] == "3"

    # all headers are required in swagger
    httpx2_mock.add_response(headers={"Content-Type": "application/json", "X-optional": "2"}, json="get")
    with pytest.raises(HeadersMissingError) as e:
        api._.get()
    assert list(e.value.missing) == ["x-required"]


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_parameter_collectionFormat_v20(httpx2_mock, with_paths_parameter_collectionFormat_v20):
    httpx2_mock.add_response(status_code=204)
    api = OpenAPI(URLBASE, with_paths_parameter_collectionFormat_v20, session_factory=httpx2.Client)
    api._.multi(parameters={"a": ["a", "b"]})
    assert httpx2_mock.get_requests()[-1].url.params.get_list("a") == ["a", "b"]

    api._.nested(parameters={"a": [[1, 2], [3]]})
    assert httpx2_mock.get_requests()[-1].url.params.get_list("a") == ["1,2|3"]


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_paths_parameter_format_v20(httpx2_mock, with_paths_parameter_format_v20):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="ok")
    api = OpenAPI(URLBASE, with_paths_parameter_format_v20, session_factory=httpx2.Client)

    parameters = {
        "array": ["blue", "black", "brown"],
        "string": "blue",
    }
    r = api._.path(parameters=parameters)
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))
    assert u.parts[4] == "blue|black|brown"
    assert u.parts[5] == "op"  # operation level overrides path level

    api._.path(parameters={"string": "../x", "array": ["a|b", "c/d"]})
    assert httpx2_mock.get_requests()[-1].url.raw_path.endswith(b"/path/..%2Fx/a%7Cb|c%2Fd/op")

    r = api._.query(parameters=parameters)
    request = httpx2_mock.get_requests()[-1]
    u = yarl.URL(str(request.url))
    assert u.query["default"] == "default"
    assert u.query["string"] == "blue"
    assert u.query["array"] == "blue\tblack\tbrown"

    params = {x.name: "" for x in api._.formdata.operation.parameters}
    params["file0"] = ("file0name", io.BytesIO(b"x"), "ct")
    params["file1"] = ("file1name", io.BytesIO(b"y"), "ct")
    params["note"] = "a note"
    result = api._.formdata(parameters=params)
    request = httpx2_mock.get_requests()[-1]

    fields, files = {}, {}

    def on_field(field):
        fields[field.field_name] = field.value

    def on_file(file):
        file.file_object.seek(0)
        files[file.field_name] = (file.file_name.decode(), file.file_object)

    python_multipart.parse_form(request.headers, io.BytesIO(request.content), on_field, on_file)
    assert fields == {b"note": b"a note"}

    ms = MultipartStream({}, files=files)

    assert (
        (f := ms.fields[0]) is not None
        and f.filename == "file0name"
        #        and f.headers["Content-Type"] == "ct"
        and f.file.read() == b"x"
    )
    assert (
        (f := ms.fields[1]) is not None
        and f.filename == "file1name"
        #        and f.headers["Content-Type"] == "ct"
        and f.file.read() == b"y"
    )
    assert result == "ok"

    params = {"A": "a", "B": 5}
    result = api._.urlencoded(parameters=params)
    request = httpx2_mock.get_requests()[-1]
    assert (v := urllib.parse.parse_qs(request.content.decode())) is not None and v["A"] == ["a"] and v["B"] == ["5"]
    assert result == "ok"

    dd = copy.deepcopy(with_paths_parameter_format_v20)
    dd["paths"]["/urlencoded"]["post"]["consumes"] = ["application/json"]
    api = OpenAPI(URLBASE, dd, session_factory=httpx2.Client)
    with pytest.raises(ValueError, match="operation does not consume form data but parameter A is formData"):
        api._.urlencoded(parameters=params)


def test_paths_response_file(httpx2_mock, with_paths_parameter_format_v20):
    httpx2_mock.add_response(headers={"Content-Type": "application/octet-stream"}, content=b"\x00")
    api = OpenAPI(URLBASE, with_paths_parameter_format_v20, session_factory=httpx2.Client)
    f = api._.getfile()
    assert f == b"\x00"


def test_paths_stream(httpx2_mock, with_paths_parameter_format_v20):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="ok")
    api = OpenAPI(URLBASE, with_paths_parameter_format_v20, session_factory=httpx2.Client)

    parameters = {
        "array": ["blue", "black", "brown"],
        "string": "blue",
    }
    req = api.createRequest("path")
    streamresponse = req.stream(parameters=parameters)
    for i in streamresponse.result.iter_bytes():
        continue
    streamresponse.session.close()
