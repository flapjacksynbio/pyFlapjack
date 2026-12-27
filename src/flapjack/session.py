"""Explicit local sessions. Never select a destination from the environment."""

import argparse
import getpass
import json
import sys
import warnings

from requests import RequestException

from .flapjack import Flapjack, FlapjackError

LOCAL = "http://127.0.0.1:8000"
SERVICE = "pyflapjack:" + LOCAL
ACCOUNT = "session"


def _store():
    if sys.platform != "darwin":
        raise FlapjackError("Saved sessions require macOS. Use Flapjack.from_env() elsewhere.")
    try:
        # Select the system Keychain explicitly. Never fall back to a file backend.
        from keyring.backends.macOS import Keyring
    except ImportError:
        raise FlapjackError("Install pyflapjack with the session extra.") from None
    return Keyring()


def load(cls):
    raw = _store().get_password(SERVICE, ACCOUNT)
    if not raw:
        raise FlapjackError("No saved session. Run pyflapjack login.")
    data = json.loads(raw)
    api = cls(LOCAL)
    api.log_in_token(data["username"], data["access"], data.get("refresh"))
    return api


def _login(remember):
    store = _store()
    if store.get_password(SERVICE, ACCOUNT):
        raise FlapjackError("Run pyflapjack logout before replacing a saved session.")
    if not sys.stdin.isatty():
        raise FlapjackError("Run login in a terminal.")
    api = Flapjack(LOCAL)
    username = input(f"Username or email for {LOCAL}: ").strip()
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        api.log_in(username, getpass.getpass("Password: "))
    api.user_info()
    data = {"username": api.username, "access": api.access_token}
    if remember:
        data["refresh"] = api.refresh_token
    store.set_password(SERVICE, ACCOUNT, json.dumps(data))
    print("Signed in. Saved " + ("access and refresh tokens." if remember else "access token only."))


def _logout():
    store = _store()
    if not store.get_password(SERVICE, ACCOUNT):
        print("No saved session.")
        return
    api = Flapjack.from_session()
    try:
        api.log_out()
    except RequestException:
        raise FlapjackError("Could not confirm refresh token revocation. Removing local session.") from None
    finally:
        store.delete_password(SERVICE, ACCOUNT)
    print("Cleared saved session. Issued access tokens remain valid until expiry.")


def main():
    parser = argparse.ArgumentParser(description=f"Local Flapjack session for {LOCAL}")
    commands = parser.add_subparsers(dest="action", required=True)
    login = commands.add_parser("login", help="Sign in using a hidden password prompt")
    login.add_argument("--remember", action="store_true", help="Also save the refresh token")
    commands.add_parser("status", help="Check the account using the API")
    commands.add_parser("logout", help="Clear the session and revoke any saved refresh token")
    args = parser.parse_args()
    try:
        if args.action == "login":
            _login(args.remember)
        elif args.action == "logout":
            _logout()
        else:
            user = Flapjack.from_session().user_info()
            print(f"Signed in to {LOCAL} as {user['username']}")
    except FlapjackError as error:
        parser.exit(1, f"{error}\n")
    except RequestException as error:
        code = error.response.status_code if error.response is not None else None
        message = ("Login rejected or session expired. Check credentials or log out and back in."
                   if code in (400, 401, 403) else "Check the local Flapjack API.")
        parser.exit(1, message + "\n")
    except (EOFError, getpass.GetPassWarning, KeyboardInterrupt):
        parser.exit(1, "Login cancelled. Use an interactive terminal.\n")


if __name__ == "__main__":
    main()
