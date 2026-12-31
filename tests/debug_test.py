import json

import httpx2
import pytest
import yaml

import aiopenapi3.debug
from aiopenapi3 import OpenAPI, ResponseSchemaError


def test_debug_log(httpx2_mock, petstore_expanded):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json={"foo": 1})

    def debug_session_factory(*args, **kwargs) -> httpx2.Client:
        s = httpx2.Client(*args, event_hooks=aiopenapi3.debug.httpx_debug_event_hooks(), **kwargs)
        return s

    api = OpenAPI("test.yaml", petstore_expanded, session_factory=debug_session_factory)

    with pytest.raises(ResponseSchemaError) as r:
        p = api._.find_pet_by_id(data={}, parameters={"id": 1})


@pytest.mark.asyncio(loop_scope="session")
async def test_debug_log_async(httpx2_mock, petstore_expanded):
    httpx2_mock.add_response(headers={"Content-Type": "application/json"}, json={"foo": 1})

    def debug_session_factory(*args, **kwargs) -> httpx2.AsyncClient:
        s = httpx2.AsyncClient(*args, event_hooks=aiopenapi3.debug.httpx_debug_event_hooks_async(), **kwargs)
        return s

    api = OpenAPI("test.yaml", petstore_expanded, session_factory=debug_session_factory)

    with pytest.raises(ResponseSchemaError) as r:
        p = await api._.find_pet_by_id(data={}, parameters={"id": 1})


def test_debug_log_body(httpx2_mock, petstore_expanded, capsys):
    httpx2_mock.add_response(json={"id": 1, "name": "pet", "properties": None})

    def debug_session_factory(*args, **kwargs) -> httpx2.Client:
        return httpx2.Client(*args, event_hooks=aiopenapi3.debug.httpx_debug_event_hooks(), **kwargs)

    api = OpenAPI("test.yaml", petstore_expanded, session_factory=debug_session_factory)
    api._.addPet(data={"name": "pet"})
    assert json.dumps({"name": "pet"}, indent=4) in capsys.readouterr().out


@pytest.mark.parametrize("name", ["debug-test.yaml", "debug-test.json"])
def test_debug_dump(petstore_expanded, tmp_path, name):
    path = tmp_path / name
    OpenAPI.loads(
        "test.json", json.dumps(petstore_expanded), plugins=[aiopenapi3.debug.DescriptionDocumentDumper(path)]
    )
    assert yaml.safe_load(path.read_text()) == petstore_expanded
