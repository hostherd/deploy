"""A local stand-in for HostHerd's deploy API (CONTRACT.md, section A), GitHub's OIDC token
service, and the object storage a signed upload address points at, all on one port.

It checks every request against the contract and answers 400 with the reason when one is
wrong, so the action's log shows what broke.
"""

import hashlib
import json
import re
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

API = "/api/deploy/v1"
AUDIENCE = "https://app.hostherd.com"
REQUEST_TOKEN = "runner-request-token"
GITHUB_TOKEN = "eyJhbGciOiJSUzI1NiJ9.eyJyZXBvc2l0b3J5Ijoib2N0by9zaG9wIn0.c2lnbmF0dXJl"
RELEASE_ID = re.compile(r"r\d{12}-[0-9a-f]{7}")
# The portal's rules for paths, which every HostHerd server can serve: a page, and a pattern whose only `*` ends it.
PAGE = re.compile(r"/[A-Za-z0-9._~/-]*\.html")
PATTERN = re.compile(r"/[A-Za-z0-9._~/-]*\*?")
SITE = "site_shop2k7qd4xa5m3e"
OTHER_SITE = "site_abcdefghijklmnop"
# Messages that share no words with the action's own, so a test proves it branches on reason.
NEWER_RELEASE = "Release r261216090000-aaaaaaa came from a later run."
TOO_MANY_UPLOADS = "Three releases of staging are still on their way."
SIGNATURE = "X-Amz-Signature=8b1f5e0c2d7a"
HELD_AT = {"release": "r261201090000-0ld0000", "since": "2026-12-01T09:00:00Z"}
REFUSED_TOKEN = "The token's audience is not https://app.hostherd.com."
FAILED_REASON = "has no index.html at its top"
NOT_CONNECTED = (
    "This branch isn't connected; it builds and checks only. "
    "Connected: main (production), staging (staging)."
)


@dataclass
class Scenario:
    connected: bool = True
    refuse_token: bool = False
    outcome: str = "live"  # live, failed or never
    environment: str = "staging"
    busy_polls: int = 0  # how many polls answer 503 first
    busy_target: int = 0  # how many POST /target answer 503 first
    refuse_release: tuple = ()  # (status, reason, message) for POST /releases
    refuse_upload: bool = False  # the signed address answers 403
    held: str = ""  # "uploaded": held from the /uploaded answer on; "poll": only GET says so
    commit: str = ""  # the commit GitHub's token names; set by the test
    no_domain: bool = False  # no domain points to the server yet: no address


@dataclass
class Seen:
    calls: list = field(default_factory=list)  # (method, path)
    audiences: list = field(default_factory=list)
    releases: dict = field(default_factory=dict)  # id: the POST /releases body
    uploads: dict = field(default_factory=dict)  # id: bytes
    upload_headers: dict = field(default_factory=dict)  # id: {lowercase name: value}
    polls: int = 0
    targets: int = 0


class FakePortal:
    def __init__(self, scenario: Scenario):
        self.scenario = scenario
        self.seen = Seen()
        portal = self

        class Handler(_Handler):
            fake = portal

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class _Handler(BaseHTTPRequestHandler):
    fake: FakePortal

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PUT(self):
        self.route("PUT")

    def answer(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def refuse(self, status: int, message: str, reason: str = "") -> None:
        answer = {"message": message, "status": status}
        if reason:
            answer["reason"] = reason
        self.answer(status, answer)

    def route(self, method: str) -> None:
        url = urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        seen, scenario = self.fake.seen, self.fake.scenario
        seen.calls.append((method, url.path))
        if url.path == "/oidc":
            return self.github_token(url.query)
        if url.path.startswith("/storage/"):
            return self.store(method, url.path.removeprefix("/storage/"), body)
        if self.headers.get("Authorization") != f"Bearer {GITHUB_TOKEN}" or scenario.refuse_token:
            return self.refuse(401, REFUSED_TOKEN)
        site = self.headers.get("HostHerd-Site")
        if not site:
            return self.refuse(400, "This request names no site.", "missing_site")
        if site != SITE:
            return self.refuse(404, f"There is no site {site} for octo/shop.", "unknown_site")
        if method != "GET" and self.headers.get("Content-Type") != "application/json":
            return self.refuse(400, "A POST must say Content-Type: application/json.")
        path = url.path.removeprefix(API)
        if (method, path) == ("POST", "/target"):
            seen.targets += 1
            if seen.targets <= scenario.busy_target:
                return self.refuse(503, "Restarting.")
            return self.target(body)
        if (method, path) == ("POST", "/releases"):
            return self.create_release(body)
        release = re.fullmatch(r"/releases/([^/]+)(/uploaded)?", path)
        if release and method == "POST" and release[2]:
            return self.mark_uploaded(release[1])
        if release and method == "GET" and not release[2]:
            return self.release_state(release[1])
        return self.refuse(404, f"No such endpoint: {method} {url.path}")

    def github_token(self, query: str) -> None:
        if self.headers.get("Authorization") != f"bearer {REQUEST_TOKEN}":
            return self.refuse(401, "The runner's request token is wrong.")
        audience = parse_qs(query).get("audience", [""])[0]
        self.fake.seen.audiences.append(audience)
        self.answer(200, {"value": GITHUB_TOKEN})

    def target(self, body: bytes) -> None:
        if body:
            return self.refuse(400, "POST /target takes an empty body.")
        environment = self.fake.scenario.environment
        if not self.fake.scenario.connected:
            return self.answer(200, {"connected": False, "reason": "branch", "message": NOT_CONNECTED})
        domain = "shop.example" if environment == "production" else f"{environment}.shop.example"
        self.answer(
            200,
            {
                "connected": True,
                "site": "shop",
                "environment": environment,
                "production": environment == "production",
                "domains": [] if self.fake.scenario.no_domain else [domain],
                "address": None if self.fake.scenario.no_domain else f"https://{domain}",
            },
        )

    def create_release(self, body: bytes) -> None:
        release = json.loads(body)
        problems = []
        if not RELEASE_ID.fullmatch(str(release.get("release"))):
            problems.append("release is not r<yymmddHHMMSS>-<commit 7>")
        if not re.fullmatch(r"[0-9a-f]{40}", str(release.get("commit"))):
            problems.append("commit is not 40 hex")
        elif not str(release["release"]).endswith(release["commit"][:7]):
            problems.append("release doesn't end with the commit")
        if not re.fullmatch(r"[0-9a-f]{64}", str(release.get("sha256"))):
            problems.append("sha256 is not 64 hex")
        if not isinstance(release.get("size"), int) or not 0 < release["size"] <= 1 << 30:
            problems.append("size is not 1 byte to 1 GiB")
        # The portal takes actor and run from the token, so only message counts.
        for key in ("message",):
            if not isinstance(release.get(key), str) or not release[key]:
                problems.append(f"{key} is missing")
        problems += config_problems(release.get("config"))
        if problems:
            return self.refuse(400, "; ".join(problems), "test_found_a_contract_problem")
        if release["commit"] != self.fake.scenario.commit:
            return self.refuse(400, "This commit isn't the one GitHub's token names.", "wrong_commit")
        if release["release"] in self.fake.seen.releases:
            return self.refuse(409, "That release id is used already.", "release_exists")
        if self.fake.scenario.refuse_release:
            status, reason, message = self.fake.scenario.refuse_release
            return self.refuse(status, message, reason)
        self.fake.seen.releases[release["release"]] = release
        self.answer(
            201,
            {
                "id": release["release"],
                "upload": {
                    "url": f"{self.fake.url}/storage/{release['release']}?{SIGNATURE}",
                    "method": "PUT",
                    "headers": {"content-type": "application/gzip"},
                    "expires": "2026-12-15T19:00:00Z",
                },
            },
        )

    def store(self, method: str, release: str, body: bytes) -> None:
        if method != "PUT":
            return self.refuse(405, "The signed address takes a PUT.")
        if self.fake.scenario.refuse_upload:
            return self.refuse(403, "Signature expired.")
        self.fake.seen.uploads[release] = body
        self.fake.seen.upload_headers[release] = {name.lower(): value for name, value in self.headers.items()}
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def mark_uploaded(self, release_id: str) -> None:
        release = self.fake.seen.releases.get(release_id)
        if release is None:
            return self.refuse(404, f"No release {release_id}.", "unknown_release")
        data = self.fake.seen.uploads.get(release_id, b"")
        if len(data) != release["size"] or hashlib.sha256(data).hexdigest() != release["sha256"]:
            return self.refuse(409, "The archive in storage doesn't match the release.", "not_uploaded")
        answer = self.state_of(release_id, "uploaded")
        if self.fake.scenario.held == "uploaded":
            answer["held"] = HELD_AT
        self.answer(200, answer)

    def release_state(self, release_id: str) -> None:
        if release_id not in self.fake.seen.releases:
            return self.refuse(404, f"No release {release_id}.", "unknown_release")
        self.fake.seen.polls += 1
        if self.fake.seen.polls <= self.fake.scenario.busy_polls:
            return self.refuse(503, "Busy.")
        outcome = self.fake.scenario.outcome
        if outcome == "live" and self.fake.seen.polls >= 2 + self.fake.scenario.busy_polls:
            return self.answer(200, self.state_of(release_id, "live"))
        if outcome == "failed":
            return self.answer(200, self.state_of(release_id, "failed", FAILED_REASON))
        answer = self.state_of(release_id, "uploaded")
        if self.fake.scenario.held:
            answer["held"] = HELD_AT
        self.answer(200, answer)

    def state_of(self, release_id: str, state: str, message: str | None = None) -> dict:
        environment = self.fake.scenario.environment
        domain = "shop.example" if environment == "production" else f"{environment}.shop.example"
        return {
            "id": release_id,
            "state": state,
            "message": message,
            "live_at": "2026-12-15T18:45:00Z" if state == "live" else None,
            "address": None if self.fake.scenario.no_domain else f"https://{domain}",
        }


def config_problems(config) -> list[str]:
    """The portal's schema for config is strict: these keys, these types, nothing else."""
    if not isinstance(config, dict) or set(config) != {"build", "serve"}:
        return ["config must hold build and serve only"]
    build, serve = config["build"], config["serve"]
    problems = []
    if not isinstance(build, dict) or set(build) != {"command", "output", "node"}:
        return ["config.build must hold command, output and node"]
    if not isinstance(serve, dict) or set(serve) != {"single_page_app", "not_found", "immutable"}:
        return ["config.serve must hold single_page_app, not_found and immutable"]
    if build["command"] is not None and (not isinstance(build["command"], str) or not build["command"]):
        problems.append("config.build.command is not a command or null")
    if not isinstance(build["output"], str) or not build["output"]:
        problems.append("config.build.output is not a folder")
    if build["node"] is not None and (not isinstance(build["node"], str) or not 0 < len(build["node"]) <= 20):
        problems.append("config.build.node is not a version (text, at most 20 characters) or null")
    if not isinstance(serve["single_page_app"], bool):
        problems.append("config.serve.single_page_app is not true or false")
    if serve["not_found"] is not None and not PAGE.fullmatch(str(serve["not_found"])):
        problems.append("config.serve.not_found is not /<page>.html or null")
    if not isinstance(serve["immutable"], list) or not all(
        isinstance(path, str) and PATTERN.fullmatch(path) and path != "/*" for path in serve["immutable"]
    ):
        problems.append("config.serve.immutable is not a list of paths")
    return problems
