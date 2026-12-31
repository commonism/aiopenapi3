import copy

import httpx2
import pytest
from pytest_httpx2 import IteratorStream

from aiopenapi3 import OpenAPI, v32
from aiopenapi3.errors import OperationIdDuplicationError


def test_Components():
    # mediaTypes
    pass


def test_Example():
    # dataValue
    # serializedValue
    pass


def test_Encoding():
    # encoding
    # prefixEncoding
    # itemEncoding
    pass


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
@pytest.mark.asyncio(loop_scope="session")
async def test_MediaType(httpx2_mock, with_schema_itemSchema):
    # itemSchema
    import pydantic

    api = OpenAPI("https://example.org/api/", with_schema_itemSchema, session_factory=httpx2.AsyncClient)

    records = with_schema_itemSchema["components"]["examples"]["LogJSONPerLine"]["value"].strip("\n").split("\n")

    ServerSentEvent: pydantic.BaseModel = api.components.schemas["ServerSentEvent"].get_type()
    t = pydantic.TypeAdapter(list[ServerSentEvent])
    ct = "\n\n".join(f"data: {i}\n: {idx}" for idx, i in enumerate(records * 16))

    httpx2_mock.add_response(
        url="https://example.org/api/json_seq",
        headers={"Content-Type": "application/json-seq"},
        stream=IteratorStream([b"\x1e" + i.encode() + b"\n" for i in (records * 16)]),
    )
    httpx2_mock.add_response(
        url="https://example.org/api/jsonl",
        headers={"Content-Type": "application/jsonl"},
        stream=IteratorStream([i.encode() + b"\n" for i in (records * 16)]),
    )
    httpx2_mock.add_response(
        url="https://example.org/api/ndjson",
        headers={"Content-Type": "application/x-ndjson"},
        stream=IteratorStream([i.encode() + b"\n" for i in (records * 16)]),
    )
    httpx2_mock.add_response(
        url="https://example.org/api/text_events", headers={"Content-Type": "text/event-stream"}, content=ct
    )

    import aiopenapi3.v30

    req: aiopenapi3.v30.glue.AsyncRequest
    req = api.createRequest("json_seq")
    async with req.sequence() as sequence:
        async for obj in sequence:
            print(obj)

    req = api.createRequest("jsonl")
    async with req.sequence() as sequence:
        async for obj in sequence:
            print(obj)

    req = api.createRequest("ndjson")
    async with req.sequence() as sequence:
        async for obj in sequence:
            print(obj)

    req = api.createRequest("text_events")
    async with req.sequence() as sequence:
        async for obj in sequence:
            print(obj)

    # prefixEncoding
    # itemEncoding


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_MediaType_itemSchema_sync(httpx2_mock, with_schema_itemSchema):
    # itemSchema
    import pydantic

    api = OpenAPI("https://example.org/api/", with_schema_itemSchema, session_factory=httpx2.Client)
    LogEntry: pydantic.BaseModel = api.components.schemas["LogEntry"].get_type()
    Log: pydantic.BaseModel = api.components.schemas["Log"].get_type()

    records = with_schema_itemSchema["components"]["examples"]["LogJSONPerLine"]["value"].strip("\n").split("\n")

    ServerSentEvent: pydantic.BaseModel = api.components.schemas["ServerSentEvent"].get_type()
    t = pydantic.TypeAdapter(list[ServerSentEvent])
    ct = "\n\n".join(f"data: {i}\n: {idx}" for idx, i in enumerate(records * 16))

    httpx2_mock.add_response(
        url="https://example.org/api/json_seq",
        headers={"Content-Type": "application/json-seq"},
        stream=IteratorStream([b"\x1e" + i.encode() + b"\n" for i in (records * 16)]),
    )
    httpx2_mock.add_response(
        url="https://example.org/api/jsonl",
        headers={"Content-Type": "application/jsonl"},
        stream=IteratorStream([i.encode() + b"\n" for i in (records * 16)]),
    )
    httpx2_mock.add_response(
        url="https://example.org/api/ndjson",
        headers={"Content-Type": "application/x-ndjson"},
        stream=IteratorStream([i.encode() + b"\n" for i in (records * 16)]),
    )
    httpx2_mock.add_response(
        url="https://example.org/api/text_events", headers={"Content-Type": "text/event-stream"}, content=ct
    )
    httpx2_mock.add_response(
        url="https://example.org/api/array",
        headers={"Content-Type": "application/json"},
        content=Log(root=[LogEntry(message=f"{i}!s") for i in range(4)]).model_dump_json(),
    )

    req = api.createRequest("json_seq")
    with req.sequence() as sequence:
        for obj in sequence:
            print(obj)

    req = api.createRequest("jsonl")
    with req.sequence() as sequence:
        for obj in sequence:
            print(obj)

    req = api.createRequest("ndjson")
    with req.sequence() as sequence:
        for obj in sequence:
            print(obj)

    req = api.createRequest("text_events")
    with req.sequence() as sequence:
        for obj in sequence:
            print(obj)

    req = api.createRequest("array")
    with req.sequence() as sequence:
        for obj in sequence:
            print(obj)


def test_sequence_text_events_fields(httpx2_mock, with_schema_itemSchema):
    httpx2_mock.add_response(headers={"Content-Type": "text/event-stream"}, content=b"x: y\ndata: a\nid: 1\n\n")
    api = OpenAPI("https://example.org/api/", with_schema_itemSchema, session_factory=httpx2.Client)
    with api._.text_events.sequence() as sequence:
        # unknown fields are ignored
        assert [i.model_dump(exclude_unset=True) for i in sequence] == [{"data": "a", "id": "1"}]


@pytest.mark.asyncio(loop_scope="session")
async def test_sequence_text_events_fields_async(httpx2_mock, with_schema_itemSchema):
    httpx2_mock.add_response(headers={"Content-Type": "text/event-stream"}, content=b"x: y\ndata: a\nid: 1\n\n")
    api = OpenAPI("https://example.org/api/", with_schema_itemSchema, session_factory=httpx2.AsyncClient)
    async with api._.text_events.sequence() as sequence:
        assert [i.model_dump(exclude_unset=True) async for i in sequence] == [{"data": "a", "id": "1"}]


def test_sequence_unsupported(httpx2_mock, with_paths_response_content_type_octet):
    httpx2_mock.add_response(headers={"Content-Type": "application/octet-stream"}, content=b"")
    api = OpenAPI("/", with_paths_response_content_type_octet, session_factory=httpx2.Client)
    with pytest.raises(NotImplementedError, match="application/octet-stream"), api._.octet.sequence():
        pass


@pytest.mark.asyncio(loop_scope="session")
async def test_sequence_unsupported_async(httpx2_mock, with_paths_response_content_type_octet):
    httpx2_mock.add_response(headers={"Content-Type": "application/octet-stream"}, content=b"")
    api = OpenAPI("/", with_paths_response_content_type_octet, session_factory=httpx2.AsyncClient)
    with pytest.raises(NotImplementedError, match="application/octet-stream"):
        async with api._.octet.sequence():
            pass


def test_Response():
    # description
    # summary
    pass


def test_PathItem_query(with_path_query):
    api = OpenAPI("https://example.org/api/", with_path_query)


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_PathItem_additionalOperations(httpx2_mock, with_path_additionalOperations):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json="ok")

    api = OpenAPI("https://example.org/api/", with_path_additionalOperations, session_factory=httpx2.Client)
    assert api._.test() == "ok"

    request: httpx2.Request = httpx2_mock.get_requests()[-1]
    assert request.method == "TEST" and request.url.path == "/api/data"

    assert api._[("/api/data", "test")]() == "ok"
    request = httpx2_mock.get_requests()[-1]
    assert request.method == "TEST" and request.url.path == "/api/data"


@pytest.mark.parametrize("tags", [["a"], []])
def test_additionalOperations_duplicate(with_path_additionalOperations, tags):
    dd = copy.deepcopy(with_path_additionalOperations)
    operations = dd["paths"]["/api/data"]["additionalOperations"]
    operations["test"]["tags"] = tags
    operations["other"] = operations["test"]
    with pytest.raises(OperationIdDuplicationError, match="test"):
        OpenAPI("https://example.org/api/", dd, use_operation_tags=True)


@pytest.mark.parametrize(
    "sf,tag", [(httpx2.Client, True), (httpx2.Client, False), (httpx2.AsyncClient, True), (httpx2.AsyncClient, False)]
)
def test_iter_additionalOperations_tags(with_schema_tags_v32, sf, tag):
    api = OpenAPI("https://example.org/api/", with_schema_tags_v32, session_factory=sf, use_operation_tags=tag)
    for _ in api._:
        continue


def test_Callback_RuntimeExpression():
    pass


def test_Root(with_schema_v32):
    api = OpenAPI("https://example.org/api/", with_schema_v32)
    # $self

    v = api.resolve_jr(api._root, None, v32.Reference(**{"$ref": "http://example.org#/components/schemas/String"}))
    assert v is not None

    # For API URLs the $self field, which identifies the OpenAPI document, is ignored and the retrieval URI is used instead.
    assert str(api.url) == "https://example.org/api/v32"

    # https://spec.openapis.org/oas/v3.2.0.html#base-uri-within-content


def test_Discriminator_defaultMapping():
    # c.f. https://github.com/pydantic/pydantic/issues/11188
    pass


def test_Server_name():
    pass


def test_Tag(httpx2_mock, with_schema_tags_v32):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, status_code=204)
    api = OpenAPI("https://example.org/api/", with_schema_tags_v32, session_factory=httpx2.Client)
    api._.external.partner.x()

    assert sorted(filter(lambda x: x.partition(".")[0] == "external", api._.Iter(api, True))) == [
        "external.partner.test",
        "external.partner.x",
    ]


@pytest.mark.parametrize("version, mediatype", [("3.1.0", {"schema": {}}), ("3.2.0", {"schema": {}})])
def test_MediaType_itemSchema_required(httpx2_mock, version, mediatype):
    spec = {
        "openapi": version,
        "info": {"title": "", "version": ""},
        "servers": [{"url": "https://example.org/api/"}],
        "paths": {
            "/jsonl": {
                "get": {
                    "operationId": "jsonl",
                    "responses": {"200": {"description": "", "content": {"application/jsonl": mediatype}}},
                }
            }
        },
    }
    httpx2_mock.add_response(headers={"Content-Type": "application/jsonl"}, content=b"{}\n")
    api = OpenAPI("https://example.org/api/", spec, session_factory=httpx2.Client)
    with (
        pytest.raises(ValueError, match="requires an OpenAPI 3.2 Media Type Object with itemSchema"),
        api.createRequest("jsonl").sequence(),
    ):
        pass


def test_additionalOperations_without_operationId():
    spec = {
        "openapi": "3.2.0",
        "info": {"title": "", "version": ""},
        "servers": [{"url": "https://example.org/"}],
        "paths": {
            "/a": {
                "get": {"operationId": "getA", "responses": {"200": {"description": ""}}},
                "additionalOperations": {"COPY": {"responses": {"200": {"description": ""}}}},
            }
        },
    }
    api = OpenAPI("https://example.org/", spec)
    assert list(api._) == ["getA"]


def test_SecurityScheme_mutualTLS(with_paths_security_mutualTLS_v32, tmp_path):
    api = OpenAPI("https://example.org/", with_paths_security_mutualTLS_v32)
    (cert := tmp_path / "cert.pem").touch()
    api.authenticate(tls=(cert, cert))
    for value, cause in (
        ("cert.pem", TypeError),
        ((cert,), ValueError),
        ((cert, tmp_path / "key.pem"), FileNotFoundError),
    ):
        with pytest.raises(ValueError, match="Invalid parameter for SecurityScheme tls mutualTLS") as e:
            api.authenticate(tls=value)
        assert type(e.value.__cause__) is cause
