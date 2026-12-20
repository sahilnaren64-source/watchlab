"""Credentials for your own nodes: never in a URL, never in output, never in JSON."""

import base64
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pytest

from watchlab import auth, cli

BTC = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"
SECRET = "alice:hunter2"


def decoded(header: str) -> str:
    assert header.startswith("Basic ")
    return base64.b64decode(header.removeprefix("Basic ")).decode()


def test_a_url_with_credentials_is_refused_by_name(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        cli.main(["--rpc", "bitcoin=http://alice:hunter2@127.0.0.1:8332", BTC])
    assert error.value.code == 2
    message = capsys.readouterr().err
    assert "must not contain a username or password" in message
    assert "WATCHLAB_BITCOIN_RPC_AUTH" in message and "WATCHLAB_BITCOIN_RPC_COOKIE" in message
    assert "hunter2" not in message


def test_the_setting_for_a_chain_refuses_credentials_too(capsys: pytest.CaptureFixture[str]) -> None:
    env = {"WATCHLAB_ETHEREUM_ENDPOINTS": "mine=https://alice:hunter2@eth.example"}
    with patch.dict(os.environ, env, clear=True), pytest.raises(SystemExit) as error:
        cli.main(["providers"])
    assert error.value.code == 2
    assert "without credentials" in capsys.readouterr().err


def test_resolve_reads_the_variable_and_names_itself() -> None:
    with patch.dict(os.environ, {"WATCHLAB_BITCOIN_RPC_AUTH": SECRET}, clear=True):
        found = auth.resolve(["bitcoin", "ethereum"])
    assert set(found) == {"bitcoin"}
    assert decoded(found["bitcoin"].header) == SECRET
    assert found["bitcoin"].source == "WATCHLAB_BITCOIN_RPC_AUTH"


def test_resolve_reads_a_cookie_file(tmp_path: Path) -> None:
    cookie = tmp_path / "cookie"
    cookie.write_text(SECRET + "\n", encoding="utf-8")
    with patch.dict(os.environ, {"WATCHLAB_BITCOIN_RPC_COOKIE": str(cookie)}, clear=True):
        found = auth.resolve(["bitcoin"])
    assert decoded(found["bitcoin"].header) == SECRET
    assert found["bitcoin"].source == "WATCHLAB_BITCOIN_RPC_COOKIE"


def test_both_variables_for_one_chain_is_an_error(tmp_path: Path) -> None:
    cookie = tmp_path / "cookie"
    cookie.write_text(SECRET, encoding="utf-8")
    env = {"WATCHLAB_BITCOIN_RPC_AUTH": SECRET, "WATCHLAB_BITCOIN_RPC_COOKIE": str(cookie)}
    with patch.dict(os.environ, env, clear=True), pytest.raises(ValueError, match="set only one"):
        auth.resolve(["bitcoin"])


def test_a_missing_cookie_file_never_prints_the_secret(tmp_path: Path) -> None:
    missing = tmp_path / "gone"
    with (
        patch.dict(os.environ, {"WATCHLAB_BITCOIN_RPC_COOKIE": str(missing)}, clear=True),
        pytest.raises(ValueError) as error,
    ):
        auth.resolve(["bitcoin"])
    assert "cannot read" in str(error.value)
    assert "hunter2" not in str(error.value)


def test_a_credential_without_a_colon_is_an_error() -> None:
    with (
        patch.dict(os.environ, {"WATCHLAB_SOLANA_RPC_AUTH": "justatoken"}, clear=True),
        pytest.raises(ValueError, match="user:password"),
    ):
        auth.resolve(["solana"])


def test_the_cli_hands_the_header_to_the_client_and_prints_only_the_source() -> None:
    out, err = io.StringIO(), io.StringIO()
    captured: dict[str, object] = {}

    class Recorder:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

        def balances(self, *args: object, **kwargs: object) -> list[object]:
            return []

    env = {"WATCHLAB_BITCOIN_RPC_AUTH": SECRET}
    with (
        patch.dict(os.environ, env, clear=True),
        patch.object(cli, "Client", Recorder),
        redirect_stdout(out),
        redirect_stderr(err),
    ):
        assert cli.main(["--json", "--rpc", "bitcoin=http://127.0.0.1:8332", BTC]) == 0
    headers = captured["auth"]
    assert isinstance(headers, dict) and decoded(headers["bitcoin"]) == SECRET
    assert "Authentication for bitcoin read from WATCHLAB_BITCOIN_RPC_AUTH." in err.getvalue()
    payload = json.loads(out.getvalue())
    assert payload["auth"] == {"bitcoin": "WATCHLAB_BITCOIN_RPC_AUTH"}
    assert "hunter2" not in out.getvalue() + err.getvalue()
