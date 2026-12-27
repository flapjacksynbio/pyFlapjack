import json
from unittest.mock import Mock

import pytest
import requests

from flapjack import Flapjack, FlapjackError, session


@pytest.fixture
def vault(monkeypatch):
    vault = Mock()
    vault.get_password.return_value = None
    monkeypatch.setattr(session, "_store", lambda: vault)
    return vault


@pytest.mark.parametrize("remember", [False, True])
def test_sign_in(monkeypatch, vault, remember, capsys):
    monkeypatch.setattr(session.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "test")
    monkeypatch.setattr(session.getpass, "getpass", lambda prompt: "private")
    monkeypatch.setattr(Flapjack, "log_in", lambda self, name, password:
                        self.log_in_token(name, "access-secret", "refresh-secret"))
    monkeypatch.setattr(Flapjack, "user_info", lambda self: {"username": "test"})
    session._login(remember)
    raw = vault.set_password.call_args.args[2]
    assert "private" not in raw
    assert ("refresh-secret" in raw) == remember
    assert "secret" not in capsys.readouterr().out
    vault.get_password.return_value = raw
    monkeypatch.setenv("FLAPJACK_HTTP_API", "https://other.example.org")
    monkeypatch.setenv("FLAPJACK_WS_API", "wss://other.example.org")
    client = Flapjack.from_session()
    assert client.http_url_base == "http://127.0.0.1:8000"
    assert client.ws_url_base == "ws://127.0.0.1:8000"
    assert bool(client.refresh_token) == remember


def test_no_session(vault):
    with pytest.raises(FlapjackError, match="No saved session"):
        Flapjack.from_session()


def test_refresh_and_logout(vault, monkeypatch):
    vault.get_password.return_value = json.dumps(dict(username="u", access="old", refresh="r"))
    def response(code, body):
        result = requests.Response()
        result.status_code = code
        result._content = json.dumps(body).encode()
        return result
    request = Mock(side_effect=[response(401, {}), response(200, {"access": "new"}),
                                response(200, {"username": "u"}), response(200, {})])
    monkeypatch.setattr(requests, "request", request)
    assert Flapjack.from_session().user_info()["username"] == "u"
    assert request.call_args_list[1].kwargs["json"] == {"refresh": "r"}
    assert request.call_args_list[2].kwargs["headers"]["Authorization"] == "Bearer new"
    session._logout()
    assert request.call_args.args[1].endswith("/auth/log_out/")
    vault.delete_password.assert_called_once_with(session.SERVICE, session.ACCOUNT)


def test_logout_offline(monkeypatch, vault):
    vault.get_password.return_value = json.dumps(dict(username="u", access="old", refresh="r"))
    monkeypatch.setattr(requests, "request", Mock(side_effect=requests.ConnectionError))
    with pytest.raises(FlapjackError, match="revocation"):
        session._logout()
    vault.delete_password.assert_called_once()
