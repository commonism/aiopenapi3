from pathlib import Path

import httpx2
import pytest

from aiopenapi3 import OpenAPI
from aiopenapi3.v30.formdata import MultipartParameter, encode_multipart_parameters


def test_encode_formdata():
    with Path("/dev/urandom").open("rb") as f:
        data = f.read(512)

    from aiopenapi3.v30 import Schema

    schema = Schema()
    ITEMS = [
        MultipartParameter("text", "text/plain", "bar", {}, schema),
        MultipartParameter("text", "text/plain", "bar", {"X-HEAD": "text"}, schema),
        MultipartParameter("audio", "audio/wav", b"jd", {}, schema),
        MultipartParameter("image", "image/png", b"jd", {}, schema),
        MultipartParameter("data", "application/octet-stream", data, {}, schema),
        MultipartParameter("mph", "application/octet-stream", data, {"X-HEAD": "mph"}, schema),
    ]

    for i in ITEMS:
        m = encode_multipart_parameters([i])
        ct = m["Content-Type"]
        data = m.as_string()
        assert data

    m = encode_multipart_parameters(ITEMS)
    data = m.as_string()
    assert data


def test_formdata_encoding(httpx2_mock, with_paths_requestbody_formdata_encoding):
    api = OpenAPI("http://localhost/api", with_paths_requestbody_formdata_encoding, session_factory=httpx2.Client)

    httpx2_mock.add_response(
        headers={"Content-Type": "application/json"},
        json="ok",
    )

    cls = api._.encoding.operation.requestBody.content["multipart/form-data"].schema_.get_type()
    data = cls(
        id="3b26b56a-b58a-4855-b26d-0c1ca5c4d071",
        address={"state": "ny"},
        # historyMetadata={"a": "a"},
        profileImage=b"\x00\01\0x2",
    )
    result = api._.encoding(data=data)
    request = httpx2_mock.get_request()

    import email

    content = request.content.decode()

    msg = email.message_from_string(
        f"""\
MIME-Version: 1.0
Content-Type: {request.headers["content-type"]}

{content}

"""
    )
    assert msg.defects == [] and msg.is_multipart()

    r = {}
    for p in msg.get_payload():
        name = p.get_param("name", header="content-disposition")
        payload = p.get_payload(decode=True)
        r[name] = payload

    assert r["address"] == b"state,ny"
    assert r["id"] == str(data.id).encode()
    assert r["profileImage"] == data.profileImage.encode()
    assert result == "ok"


def test_formdata_part_headers(httpx2_mock, with_paths_requestbody_formdata_header_content):
    import email

    httpx2_mock.add_response(status_code=204)
    api = OpenAPI("http://127.0.0.1/api", with_paths_requestbody_formdata_header_content, session_factory=httpx2.Client)
    cls = api._.meta.operation.requestBody.content["multipart/form-data"].schema_.get_type()
    api._.meta(data=cls(file="x"), parameters={"X-Count": 5, "X-Meta": {"a": "b,c"}})

    request = httpx2_mock.get_request()
    msg = email.message_from_string(
        f"MIME-Version: 1.0\nContent-Type: {request.headers['content-type']}\n\n{request.content.decode()}\n"
    )
    (part,) = msg.get_payload()
    assert part["X-Count"] == "5"
    assert part["X-Meta"] == '{"a":"b,c"}'


@pytest.mark.httpx2_mock(can_send_already_matched_responses=True)
def test_formdata_file(httpx2_mock, with_paths_requestbody_formdata_encoding):
    import io

    httpx2_mock.add_response(
        headers={"Content-Type": "application/json"},
        json="ok",
    )

    api = OpenAPI("http://localhost/api", with_paths_requestbody_formdata_encoding, session_factory=httpx2.Client)
    content = b"data"

    api._.file(data=("test.png", io.BytesIO(content)))
    request = httpx2_mock.get_requests()[-1]
    assert request.content == content

    api._.file(data=io.BytesIO(content))
    request = httpx2_mock.get_requests()[-1]
    assert request.content == content

    with pytest.raises(TypeError):
        api._.file(data=1)


def _test_speed():
    import timeit

    value = "text/plain; a=b"
    a = timeit.timeit(
        f"decode_content_type('{value}')",
        number=1000000,
        setup="from aiopenapi3.v30.formdata import decode_content_type",
    )
    print(f"{a}")
