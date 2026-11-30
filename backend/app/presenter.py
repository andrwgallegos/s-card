"""Single-process presenter sessions for the showcase deployment."""
from collections import deque
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import secrets
from threading import Lock
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/presenter", include_in_schema=False)
EXAMPLE_NOTES = Path(__file__).with_name("presenter_example.json")
COOKIE = "scard_presenter"
COOKIE_PATH = "/api/presenter"
SESSION_SECONDS = 3600
HEADERS = {"Cache-Control": "private, no-store", "Vary": "Cookie", "Referrer-Policy": "no-referrer"}


def digest(value):
    return hashlib.sha256(value.encode("utf-8", errors="surrogatepass")).digest()


class PresenterSessions:
    """One absolute expiry per login. Restarting the service closes every session."""
    def __init__(self, password, clock=time.monotonic):
        self.secret = digest(password) if password and password.strip() and 7 <= len(password) <= 256 else None
        self.clock = clock
        self.sessions = {}
        self.failures = deque()
        self.lock = Lock()

    def login(self, password, old_token):
        with self.lock:
            now = self.clock()
            while self.failures and self.failures[0] <= now - 60:
                self.failures.popleft()
            # The proxy can serve many visitors from one IP. Bound work for the whole desk.
            if len(self.failures) >= 10:
                return None, max(1, math.ceil(self.failures[0] + 60 - now))
            if not hmac.compare_digest(self.secret, digest(password)):
                self.failures.append(now)
                return None, 0
            self.sessions.pop(digest(old_token), None)
            self.sessions = {key: exp for key, exp in self.sessions.items() if exp > now}
            if len(self.sessions) >= 128:
                self.sessions.pop(next(iter(self.sessions)))
            token = secrets.token_urlsafe(32)
            self.sessions[digest(token)] = now + SESSION_SECONDS
            return token, 0

    def remaining(self, token):
        key = digest(token)
        with self.lock:
            left = math.ceil(self.sessions.get(key, 0) - self.clock())
            if left <= 0:
                self.sessions.pop(key, None)
                return 0
            return left

    def logout(self, token):
        with self.lock:
            self.sessions.pop(digest(token), None)


def failure(status, message, **headers):
    return JSONResponse({"detail": message}, status_code=status, headers={**HEADERS, **headers})


def local_http(request):
    return (request.url.scheme == "http" and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
            and request.headers.get("x-forwarded-proto", "").lower() != "https")


def check_request(request):
    """Browser origins must match the public host, including a nonstandard port."""
    if request.headers.get("sec-fetch-site") == "cross-site":
        return failure(403, "Open the team desk on the same site.")
    origin = request.headers.get("origin")
    if origin is not None:
        try:
            source = urlsplit(origin)
        except ValueError:
            return failure(403, "Open the team desk on the same site.")
        if (source.netloc.lower() != request.headers.get("host", "").lower()
                or source.scheme not in {"https", "http"} or source.path or source.query or source.fragment):
            return failure(403, "Open the team desk on the same site.")
        if source.scheme == "http" and not local_http(request):
            return failure(403, "Use the HTTPS site or open localhost on the host computer.")
    # Cloudflare terminates TLS in front of the local HTTP service. A remote
    # browser always gets a Secure cookie, even behind an HTTP reverse proxy.
    if (not local_http(request) and request.url.scheme != "https"
            and request.headers.get("x-forwarded-proto", "").lower() != "https"):
        return failure(403, "Use the HTTPS site or open localhost on the host computer.")
    if request.app.state.presenter.secret is None:
        return failure(503, "The host has not enabled the team desk.")
    return None


@router.post("/login")
async def log_in(request: Request):
    error = check_request(request)
    if error is not None:
        return error
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        return failure(415, "Enter the team password and try again.")
    body = bytearray()
    async for chunk in request.stream():
        if len(chunk) > 4096 - len(body):
            return failure(413, "The password entry is too long.")
        body.extend(chunk)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return failure(400, "Enter the team password and try again.")
    if not isinstance(data, dict) or not isinstance(data.get("password"), str) or not data["password"]:
        return failure(400, "Enter the team password and try again.")
    token, wait = request.app.state.presenter.login(data["password"], request.cookies.get(COOKIE, ""))
    if wait:
        return failure(429, "Too many attempts. Try again shortly.", **{"Retry-After": str(wait)})
    if token is None:
        return failure(401, "That password did not unlock the team desk.")
    response = Response(status_code=204, headers=HEADERS)
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, path=COOKIE_PATH,
                        secure=not local_http(request), httponly=True, samesite="strict")
    return response


@router.get("/notes")
def notes(request: Request):
    error = check_request(request)
    if error is not None:
        return error
    seconds = request.app.state.presenter.remaining(request.cookies.get(COOKIE, ""))
    if not seconds:
        return failure(401, "Unlock the team desk to read the notes.")
    path = Path(os.getenv("SCARD_PRESENTER_NOTES_FILE") or EXAMPLE_NOTES)
    try:
        topics = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return failure(503, "The host could not open the presenter notes file.")
    if not isinstance(topics, list) or not topics or not all(
        isinstance(topic, dict) and isinstance(topic.get("id"), str) for topic in topics
    ):
        return failure(503, "The presenter notes file must contain a list of topics.")
    return JSONResponse({"topics": topics, "expires_in": seconds}, headers=HEADERS)


@router.post("/logout")
def log_out(request: Request):
    error = check_request(request)
    if error is not None:
        return error
    request.app.state.presenter.logout(request.cookies.get(COOKIE, ""))
    response = Response(status_code=204, headers=HEADERS)
    response.delete_cookie(COOKIE, path=COOKIE_PATH, secure=not local_http(request),
                           httponly=True, samesite="strict")
    return response
