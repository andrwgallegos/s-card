"""Verify a host's configured presenter password through its loopback website."""
from http.client import HTTPConnection, HTTPException
from http.cookies import SimpleCookie
import json
import os
import sys


def verify(port, password):
    # A direct loopback connection bypasses system proxies and cannot follow a redirect.
    connection = HTTPConnection("127.0.0.1", port, timeout=10)

    def request(method, action, expected, body=None, headers=None):
        connection.request(method, "/api/presenter/" + action, body=body, headers=headers or {})
        response = connection.getresponse()
        content = response.read()
        if response.status != expected:
            raise RuntimeError(f"Presenter {action} returned HTTP {response.status} (expected {expected}).")
        return response.headers, content

    try:
        headers, _ = request("POST", "login", 204, json.dumps({"password": password}),
                             {"Content-Type": "application/json"})
        session = SimpleCookie(headers.get("Set-Cookie", "")).get("scard_presenter")
        if session is None:
            raise RuntimeError("Presenter sign-in returned no session.")
        cookie = {"Cookie": session.OutputString(attrs=[])}
        try:
            _, content = request("GET", "notes", 200, headers=cookie)
            if not json.loads(content).get("topics"):
                raise RuntimeError("The presenter room returned no topics.")
        finally:
            request("POST", "logout", 204, headers=cookie)
        request("GET", "notes", 401, headers=cookie)
    finally:
        connection.close()


if __name__ == "__main__":
    try:
        verify(int(os.environ["FRONTEND_PORT"]), os.environ["SCARD_PRESENTER_PASSWORD"])
    except (KeyError, OSError, RuntimeError, ValueError, HTTPException) as error:
        sys.exit(f"The local presenter check failed. {error}")
    print("Presenter sign-in, protected notes, and sign-out verified.")
