import json
from pathlib import Path

import pytest
import yarl

from aiopenapi3 import FileSystemLoader, OpenAPI, ReferenceResolutionError
from aiopenapi3.loader import ChainLoader, Loader, NullLoader, Plugins, WebLoader

SPECTPL = """
openapi: "3.0.0"
info:
  title: spec01
  version: 1.0.0
  description: |
    {description}

paths:
  /load:
    get:
      responses:
        '200':
          description: unexpected error
          content:
            application/json:
              schema:
                $ref: {jsonref}

components:
  schemas:
     Example:
       type: string
     Object:
       type: object
       properties:
         name:
            type: string
         value:
            type: boolean
"""

data = [
    ("petstore-expanded.yaml#/components/schemas/Pet", None),
    ("no-such.file.yaml#/components/schemas/Pet", ReferenceResolutionError),
    ("petstore-expanded.yaml#/components/schemas/NoSuchPet", ReferenceResolutionError),
    ("petstore-expanded.yaml#/components/schemas/Pet/nosuch", ReferenceResolutionError),
    ("petstore-expanded.yaml#/info/title/nosuch", ReferenceResolutionError),
]


@pytest.mark.parametrize("jsonref, exception", data)
def test_loader_jsonref(jsonref, exception):
    loader = FileSystemLoader(Path("tests/fixtures"))
    values = {"jsonref": jsonref, "description": ""}
    if exception is None:
        api = OpenAPI.loads("loader.yaml", SPECTPL.format(**values), loader=loader)
    else:
        with pytest.raises(exception):
            api = OpenAPI.loads("loader.yaml", SPECTPL.format(**values), loader=loader)


def test_loader_jsonref_document():
    # the error names the document with the broken Reference
    url = "parsing-paths-response-ref-invalid.yaml"
    spec = SPECTPL.format(jsonref=f"{url}#/info", description="")
    with pytest.raises(ReferenceResolutionError) as e:
        OpenAPI.loads("loader.yaml", spec, loader=FileSystemLoader(Path("tests/fixtures")))
    assert e.value.document == yarl.URL(url)


def test_loader_chain(httpx2_mock):
    content = Path("tests/fixtures/schema-array.yaml").read_bytes()
    httpx2_mock.add_response(url="https://example.org/api/web.yaml", content=content)
    httpx2_mock.add_response(url="https://example.org/api/nosuch.yaml", status_code=404)
    loader = ChainLoader(FileSystemLoader(Path("tests/fixtures")), WebLoader(yarl.URL("https://example.org/api/")))
    file = loader.get(Plugins([]), yarl.URL("schema-array.yaml"))
    assert file["openapi"] and loader.get(Plugins([]), yarl.URL("web.yaml")) == file
    with pytest.raises(FileNotFoundError, match="nosuch.yaml"):
        loader.get(Plugins([]), yarl.URL("nosuch.yaml"))


def test_load_redirect(httpx2_mock):
    httpx2_mock.add_response(status_code=302, headers={"Location": "https://example.org/new.yaml"})
    with pytest.raises(ValueError, match="Redirect to https://example.org/new.yaml"):
        OpenAPI.load_sync("https://example.org/openapi.yaml")


@pytest.mark.parametrize("path", ["../../pyproject.toml", "schema-array.yaml/../../../pyproject.toml", "/etc/hostname"])
def test_loader_filesystem_base(path):
    loader = FileSystemLoader(Path("tests/fixtures"))
    assert loader.load(Plugins([]), yarl.URL("schema-array.yaml"))
    with pytest.raises(ValueError, match="is not relative to"):
        loader.load(Plugins([]), yarl.URL(path))


def test_loader_decode():
    with pytest.raises(ValueError, match="encoding"):
        Loader.decode(b"rvice.\r\n    \xa9 2020, 3GPP Organ", codec="utf-8")


def test_loader_format():
    values = {"jsonref": "'#/components/schemas/Example'", "description": ""}
    spec = SPECTPL.format(**values)
    api = OpenAPI.loads("loader.yaml", spec)
    loader = NullLoader()
    spec = loader.parse(Plugins([]), yarl.URL("loader.yaml"), spec)
    spec = json.dumps(spec)
    api = OpenAPI.loads("loader.json", spec)


def test_loader_format_suffix():
    # neither .yaml nor .json - try both
    url = yarl.URL("https://example.org/openapi")
    assert NullLoader().parse(Plugins([]), url, "a: 1") == {"a": 1}
    assert NullLoader().parse(Plugins([]), url, '{"a":\t1}') == {"a": 1}  # yaml does not accept the tab
    with pytest.raises(ValueError, match="openapi is not yaml/json"):
        NullLoader().parse(Plugins([]), url, "a: b: c")


@pytest.mark.skip_env("GITHUB_ACTIONS")
def test_webload():
    # FIXME https://github.com/pydantic/pydantic/issues/5730
    pytest.skip()
    name = "https://raw.githubusercontent.com/Azure/azure-rest-api-specs/main/specification/network/resource-manager/Microsoft.Network/stable/2018-10-01/serviceEndpointPolicy.json"
    import yarl

    from aiopenapi3.loader import WebLoader

    loader = WebLoader(yarl.URL(name))
    api = OpenAPI.load_sync(name, loader=loader)
