import json
import os
import pstats
import shlex
import sys
from pathlib import Path

import pydantic
import pytest
import yaml

import aiopenapi3.log
from aiopenapi3.cli import main


def test_validate_cli():
    main(shlex.split("-v validate tests/fixtures/schema-yaml12-tags.yaml"))


def test_convert_cli():
    main(shlex.split("-v convert --format json tests/fixtures/schema-yaml12-tags.yaml /dev/null"))


def test_convert_cli_yaml_json(tmp_path):
    source = Path("tests/fixtures/petstore-expanded.yaml")
    json_, yaml_ = tmp_path / "petstore.json", tmp_path / "petstore.yaml"
    main(["convert", str(source), str(json_)])
    main(["convert", str(json_), str(yaml_)])
    assert json.loads(json_.read_text()) == yaml.safe_load(yaml_.read_text()) == yaml.safe_load(source.read_text())


@pytest.mark.parametrize(
    "args, expected",
    [
        ("-v validate tests/fixtures/paths-security-v20.yaml", "1 schemas total\nOK\n"),
        ("validate tests/fixtures/parsing-paths-response-ref-invalid.yaml", "Invalid path ['components', 'responses',"),
    ],
)
def test_validate_cli_output(monkeypatch, capsys, args, expected):
    monkeypatch.setattr(sys, "argv", ["aiopenapi3", *shlex.split(args)])
    main()
    assert expected in capsys.readouterr().out


def test_validate_cli_invalid(caplog, capsys):
    main(shlex.split("validate tests/fixtures/parsing-paths-invalid.yaml"))
    assert "OK" not in capsys.readouterr().out
    assert caplog.records[-1].exc_info[0] is pydantic.ValidationError


def test_profile(tmp_path):
    stats = tmp_path / "profile"
    main(shlex.split(f"--profile --profile-file {stats} validate tests/fixtures/petstore-expanded.yaml"))
    assert pstats.Stats(str(stats)).total_calls > 0


def test_plugins():
    main(
        shlex.split(
            "-L tests/fixtures -P tests/plugin_test.py:OnInit,OnDocument,OnMessage --tracemalloc -v validate plugin-base.yaml"
        )
    )


def test_plugins_invalid(tmp_path):
    plugin = tmp_path / "plugin.py"
    plugin.write_text("class P:\n    def __init__(self, a, b): ...\n")
    with pytest.raises(TypeError, match="Can't __init__ plugin"):
        main(["-P", f"{plugin}:P", "validate", "tests/fixtures/plugin-base.yaml"])
    with pytest.raises(ValueError, match="importlib"):
        main(["-P", "plugin.txt:P", "validate", "tests/fixtures/plugin-base.yaml"])


def test_tracemalloc():
    main(shlex.split("--tracemalloc validate tests/fixtures/petstore-expanded.yaml"))


def test_logging():
    os.environ["AIOPENAPI3_LOGGING_HANDLERS"] = "console"
    aiopenapi3.log.handlers = None
    main(shlex.split("validate tests/fixtures/petstore-expanded.yaml"))

    aiopenapi3.log.handlers = None
    aiopenapi3.log.init(True)


def test_call_local(httpx2_mock, capsys, tmp_path):
    spec = "tests/fixtures/paths-security-v20.yaml"
    user = {"id": 1, "name": "bozo"}
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"HeaderAuth": "secret"}))

    httpx2_mock.add_response(json=user)
    main(["call", spec, "createUser", "--authenticate", f"@{auth}", "--data", json.dumps(user)])
    assert json.loads(capsys.readouterr().out) == user
    request = httpx2_mock.get_requests()[-1]
    assert request.headers["Authorization"] == "secret"
    assert json.loads(request.content) == user

    # creates the cache, uses the cache
    for _ in range(2):
        httpx2_mock.add_response(json=[user])
        main(
            ["-C", str(tmp_path / "cache.pickle"), "call", spec, "/users", "--method", "get"]
            + ["--parameters", '{"inQuery": "q"}', "--format", "[0].name"]
        )
        assert json.loads(capsys.readouterr().out) == "bozo"
        assert httpx2_mock.get_requests()[-1].url.query == b"inQuery=q"


def test_call_local_response(httpx2_mock, capsys):
    call = "call tests/fixtures/paths-additionalOperations.yaml test --base-url https://example.org/"
    httpx2_mock.add_response(url="https://example.org/api/data", json="notok")
    main(shlex.split(call))
    assert capsys.readouterr().out.startswith("notok\nHeaders(")

    httpx2_mock.add_response(headers={"Content-Type": "application/octet-stream"}, content=b"\x00")
    main(shlex.split("call tests/fixtures/paths-parameter-format-v20.yaml getfile"))
    assert capsys.readouterr().out == "b'\\x00'\n"


def test_call():
    cache = Path("tests/data/cache.pickle")
    if cache.exists():
        cache.unlink()

    main(
        shlex.split(
            """-C tests/data/cache.pickle -P tests/petstore_test.py:OnDocument call https://petstore.swagger.io/v2/swagger.json --method post /user --authenticate '{"api_key":"special-key"}' --data '{"id":1, "username": "bozo", "firstName": "Bozo", "lastName": "Smith", "email": "bozo@email.com", "password": "letmemin", "phone": "111-222-333", "userStatus": 3 }' """
        )
    )

    auth = Path("tests/data/auth.json")
    auth.write_text(json.dumps({"petstore_auth": "test"}))

    main(
        shlex.split(
            """-C tests/data/cache.pickle -P tests/petstore_test.py:OnDocument call https://petstore.swagger.io/v2/swagger.json findPetsByStatus --parameters '{"status": ["available", "pending"]}' --authenticate @tests/data/auth.json --format "[? name=='doggie' && status == 'available'].{name:name, photo:photoUrls} | [0:2]" """
        )
    )
    main(
        shlex.split(
            """-P tests/petstore_test.py:OnDocument call https://petstore.swagger.io/v2/swagger.json findPetsByStatus --parameters '{"status": ["available", "pending"]}' --authenticate '{"petstore_auth":"test"}' --format "[? name=='doggie' && status == 'available'].{name:name, photo:photoUrls} | [0:2]" """
        )
    )
    auth.unlink()
