import json
from pathlib import Path

import pytest
import yarl

from aiopenapi3 import FileSystemLoader, OpenAPI, ReferenceResolutionError
from aiopenapi3.loader import Loader, NullLoader, Plugins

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


@pytest.mark.skip_env("GITHUB_ACTIONS")
def test_webload():
    # FIXME https://github.com/pydantic/pydantic/issues/5730
    pytest.skip()
    name = "https://raw.githubusercontent.com/Azure/azure-rest-api-specs/main/specification/network/resource-manager/Microsoft.Network/stable/2018-10-01/serviceEndpointPolicy.json"
    import yarl

    from aiopenapi3.loader import WebLoader

    loader = WebLoader(yarl.URL(name))
    api = OpenAPI.load_sync(name, loader=loader)
