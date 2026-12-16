"""Call HostHerd's deploy API, signed in with the job's GitHub OIDC token, for one site."""

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

PORTAL = "https://app.hostherd.com/api/deploy/v1"
AUDIENCE = "https://app.hostherd.com"
# For HostHerd's own tests only: a fake portal on this machine. Nothing else can stand in.
TEST_PORTAL = "HOSTHERD_TEST_PORTAL"
TEST_PORTAL_PREFIX = "http://127.0.0.1:"
# Only with the test portal: tests can't wait minutes.
TEST_PATIENCE = "HOSTHERD_TEST_WAIT_SECONDS"
# How long to wait on HostHerd: for a release to go live, or for a busy portal (503).
PATIENCE_SECONDS = 240
SITE_INPUT = "HOSTHERD_SITE"
SITE_ID = re.compile(r"^site_[a-z2-7]{16}$")
TOKEN_REUSE_SECONDS = 60
SUPPORT = "support@hostherd.com"


class NoToken(Exception):
    """GitHub gave this job no OIDC token: id-token: write is missing, or it's a fork's pull request."""


class BadSiteId(Exception):
    """The workflow gives no site id, or one that isn't."""


class PortalError(Exception):
    def __init__(self, status: int, message: str, reason: str = ""):
        super().__init__(f"{status} {reason}: {message}")
        self.status = status  # 0 when there was no answer from HostHerd
        self.message = message  # written by HostHerd for the person reading the run
        self.reason = reason  # HostHerd's code for what went wrong; "" if it gave none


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


def patience_seconds() -> float:
    if is_test_run() and os.environ.get(TEST_PATIENCE):
        return float(os.environ[TEST_PATIENCE])
    return PATIENCE_SECONDS


def site_id() -> str:
    """The site's public id, from the workflow's with: site:."""
    value = os.environ.get(SITE_INPUT, "").strip()
    if SITE_ID.fullmatch(value):
        return value
    problem = "gives no site id" if not value else f"gives '{value[:80]}', which is not a site id"
    raise BadSiteId(
        f"The workflow {problem}. Under uses: hostherd/deploy@..., write:\n\n"
        "        with:\n          site: site_...\n\n"
        f"A site id is site_ and 16 characters, lower-case letters and digits 2 to 7 "
        f"({SITE_ID.pattern}). It is on the site's page in HostHerd's portal (your server, "
        "then Sites), and your AI agent gets it when it registers the site."
    )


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
        self.site = site_id()
        self._token = ""
        self._token_time = 0.0

    def _fresh_token(self) -> str:
        # GitHub's tokens live a few minutes; a build or a wait can outlast one.
        if time.monotonic() - self._token_time > TOKEN_REUSE_SECONDS:
            self._token = github_token()
            self._token_time = time.monotonic()
        return self._token

    def call(self, method: str, path: str, body: dict | None = None, deadline: float | None = None) -> dict:
        """One API call; a 503 (HostHerd busy or restarting) is retried, backing off, until the deadline."""
        patience = patience_seconds()
        deadline = deadline or time.monotonic() + patience
        backoff = patience / 120  # 2 s, doubling up to 30 s
        while True:
            try:
                return self._call_once(method, path, body)
            except PortalError as failure:
                if failure.status != 503 or time.monotonic() + backoff > deadline:
                    raise
            print(f"HostHerd is busy (503); asking again in {backoff:.0f} s.", flush=True)
            time.sleep(backoff)
            backoff = min(backoff * 2, patience / 8)

    def _call_once(self, method: str, path: str, body: dict | None) -> dict:
        headers = {
            "Authorization": f"Bearer {self._fresh_token()}",
            "HostHerd-Site": self.site,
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
            raise PortalError(refused.code, *_message_and_reason(refused)) from refused
        except (OSError, http.client.HTTPException) as unreachable:
            reason = getattr(unreachable, "reason", unreachable)
            raise PortalError(0, f"Couldn't reach HostHerd ({reason})") from unreachable
        except ValueError as garbled:
            raise PortalError(0, f"HostHerd sent an answer that isn't JSON ({garbled})") from garbled


def _message_and_reason(refused: urllib.error.HTTPError) -> tuple[str, str]:
    try:
        answer = json.load(refused)
        return str(answer.get("message") or ""), str(answer.get("reason") or "")
    except (ValueError, AttributeError):
        return "", ""


def held_message(release: dict) -> str:
    """Non-empty while the environment is held at an older release, which this one then waits behind."""
    held = release.get("held")
    if release.get("state") != "uploaded" or not isinstance(held, dict):
        return ""
    return (
        f"This environment is held at {held.get('release')} since {held.get('since')}; "
        "this release goes live when someone resumes it in the portal."
    )


# One line beside HostHerd's own message, by the reason HostHerd gives. A reason this
# list doesn't know gets HostHerd's message alone.
HINTS = {
    "missing_site": "Add with: site: site_... under uses: hostherd/deploy@... in the workflow.",
    "wrong_commit": f"Run the workflow again; if it repeats, write to {SUPPORT} with this run's link.",
    "repository_mismatch": "Check the site: id in the workflow: that site belongs to another repository.",
    "server_cancelled": f"Nothing can be published to that server; write to {SUPPORT} if that's a surprise.",
    "event_not_allowed": "Only pushes and manual runs (workflow_dispatch) publish.",
    "branch_not_connected": "Connect this branch to an environment in HostHerd's portal to publish it.",
    "unknown_site": (
        "Check the site: id in the workflow against the site's page in HostHerd's portal "
        "(your server, then Sites)."
    ),
    "unknown_release": "Run the workflow again.",
    "release_exists": "Run the workflow again.",
    "newer_release": "Nothing changed: a later run of this branch published first, so this older one stops.",
    "too_many_uploads": "Let the other runs of this branch finish, then run this workflow again.",
    "not_uploaded": "Run the workflow again.",
}


def _sentence(text: str) -> str:
    return text if text.endswith((".", "!", "?")) else f"{text}."


def explained(failure: Exception) -> str:
    """What went wrong talking to HostHerd, and what to do, in plain words."""
    if isinstance(failure, BadSiteId):
        return str(failure)
    if isinstance(failure, NoToken):
        return (
            "GitHub gave this job no sign-in token for HostHerd. In the workflow file, "
            "add id-token: write under permissions:, next to contents: read."
        )
    assert isinstance(failure, PortalError)
    again = f"Run the workflow again; if it keeps failing, write to {SUPPORT} with this run's link."
    if failure.status == 0:
        return f"{_sentence(failure.message)} {again}"
    said = _sentence(failure.message) if failure.message else f"HostHerd answered {failure.status}."
    if failure.reason:
        hint = HINTS.get(failure.reason, "")
    else:
        hint = {
            401: "HostHerd didn't accept GitHub's proof of this repository and branch.",
            413: "The limits: https://github.com/hostherd/deploy#limits",
            429: "Run the workflow again in a few minutes.",
            503: f"HostHerd stayed unavailable for {patience_seconds():.0f} seconds. {again}",
        }.get(failure.status, "" if failure.message else again)
    return f"{said} {hint}".strip()
