"""Call HostHerd's deploy API, signed in with the job's GitHub OIDC token."""

import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

PORTAL = "https://app.hostherd.com/api/deploy/v1"
AUDIENCE = "https://app.hostherd.com"
# For HostHerd's own tests only: a fake portal on this machine. Nothing else can stand in.
TEST_PORTAL = "HOSTHERD_TEST_PORTAL"
TEST_PORTAL_PREFIX = "http://127.0.0.1:"
TOKEN_REUSE_SECONDS = 60
SUPPORT = "support@hostherd.com"


class NoToken(Exception):
    """GitHub gave this job no OIDC token: id-token: write is missing, or it's a fork's pull request."""


class PortalError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"{status}: {message}")
        self.status = status  # 0 when there was no answer from HostHerd
        self.message = message


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the token to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirects)


def portal_url() -> str:
    override = os.environ.get(TEST_PORTAL, "")
    if not override:
        return PORTAL
    if not override.startswith(TEST_PORTAL_PREFIX):
        raise SystemExit(f"::error::{TEST_PORTAL} is for HostHerd's own tests: remove it from the workflow.")
    return override.rstrip("/")


def is_test_run() -> bool:
    return bool(os.environ.get(TEST_PORTAL))


def github_token() -> str:
    request_url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    request_token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not request_url or not request_token:
        raise NoToken()
    separator = "&" if "?" in request_url else "?"
    url = f"{request_url}{separator}audience={urllib.parse.quote(AUDIENCE, safe='')}"
    request = urllib.request.Request(url, headers={"Authorization": f"bearer {request_token}"})
    try:
        with _opener.open(request, timeout=30) as answer:
            return json.load(answer)["value"]
    except (OSError, http.client.HTTPException, ValueError, KeyError) as failure:
        raise PortalError(0, f"Couldn't get a sign-in token from GitHub ({failure})") from failure


class Portal:
    def __init__(self):
        self.url = portal_url()
        self._token = ""
        self._token_time = 0.0

    def _fresh_token(self) -> str:
        # GitHub's tokens live a few minutes; a build or a wait can outlast one.
        if time.monotonic() - self._token_time > TOKEN_REUSE_SECONDS:
            self._token = github_token()
            self._token_time = time.monotonic()
        return self._token

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        headers = {
            "Authorization": f"Bearer {self._fresh_token()}",
            "Accept": "application/json",
            "User-Agent": "hostherd-deploy",
        }
        data = None
        if method != "GET":
            data = json.dumps(body).encode() if body is not None else b""
            # Else urllib labels even an empty body a form, which the portal (SvelteKit)
            # refuses as a cross-site form post.
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        try:
            with _opener.open(request, timeout=30) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as refused:
            raise PortalError(refused.code, _message_of(refused)) from refused
        except (OSError, http.client.HTTPException) as unreachable:
            reason = getattr(unreachable, "reason", unreachable)
            raise PortalError(0, f"Couldn't reach HostHerd ({reason})") from unreachable
        except ValueError as garbled:
            raise PortalError(0, f"HostHerd sent an answer that isn't JSON ({garbled})") from garbled


def _message_of(refused: urllib.error.HTTPError) -> str:
    try:
        return str(json.load(refused).get("message") or "")
    except (ValueError, AttributeError):
        return ""


def held_message(release: dict) -> str:
    """Non-empty while the environment is held at an older release, which this one then waits behind."""
    held = release.get("held")
    if release.get("state") != "uploaded" or not isinstance(held, dict):
        return ""
    return (
        f"This environment is held at {held.get('release')} since {held.get('since')}; "
        "this release goes live when someone resumes it in the portal."
    )


def explained(failure: Exception) -> str:
    """What went wrong talking to HostHerd, and what to do, in plain words."""
    if isinstance(failure, NoToken):
        return (
            "GitHub gave this job no sign-in token for HostHerd. In the workflow file, "
            "add id-token: write under permissions:, next to contents: read."
        )
    assert isinstance(failure, PortalError)
    says = f" HostHerd says: {failure.message}" if failure.message else ""
    again = f" Run the workflow again; if it keeps failing, write to {SUPPORT} with this run's link."
    repository = os.environ.get("GITHUB_REPOSITORY", "this repository")
    return {
        0: f"{failure.message}.{again}",
        401: f"HostHerd didn't accept GitHub's proof of this repository and branch.{says}",
        403: f"HostHerd doesn't publish from this run.{says}",
        404: (
            f"HostHerd has no site for {repository}. Add it in HostHerd's portal (your server, "
            f"then Sites), or ask your AI agent to.{says}"
        ),
        409: f"This release's name is taken already: run the workflow again.{says}",
        413: f"The site is too large for HostHerd.{says}",
        429: f"HostHerd is busy: run the workflow again in a few minutes.{says}",
    }.get(failure.status, f"HostHerd answered {failure.status}.{says}{again}")
