"""End to end: action.yml's steps, run locally against a fake portal, OIDC service and storage."""

import json
import os
import tarfile
from pathlib import Path

import pytest
from conftest import COMMIT_MESSAGE, git
from fake_portal import (
    API,
    AUDIENCE,
    FAILED_REASON,
    HELD_AT,
    NEWER_RELEASE,
    NOT_CONNECTED,
    OTHER_SITE,
    REFUSED_TOKEN,
    SIGNATURE,
    SITE,
    TOO_MANY_UPLOADS,
    REQUEST_TOKEN,
    RELEASE_ID,
    FakePortal,
    Scenario,
)
from run_action import TOOLS, Run, run_action

SETUP_NODE = "actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce"


@pytest.fixture
def portal():
    started = []

    def start(**scenario) -> FakePortal:
        fake = FakePortal(Scenario(**scenario))
        started.append(fake)
        return fake

    yield start
    for fake in started:
        fake.close()


def act(
    workspace: Path,
    event: str,
    branch: str,
    fake: FakePortal,
    with_token: bool = True,
    fork: bool = False,
    site: str = SITE,
) -> Run:
    runner_temp = workspace.parent / "runner-temp"
    runner_temp.mkdir()
    event_file = runner_temp / "event.json"
    event_file.write_text(json.dumps({"repository": {"full_name": "octo/shop", "fork": fork}}))
    ref = "refs/pull/7/merge" if event == "pull_request" else f"refs/heads/{branch}"
    env = {
        "PATH": f"{TOOLS}:{os.environ['PATH']}",
        "HOME": os.environ["HOME"],
        "LANG": "C.UTF-8",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "CI": "true",
        "GITHUB_ACTIONS": "true",
        "GITHUB_EVENT_NAME": event,
        "GITHUB_EVENT_PATH": str(event_file),
        "GITHUB_REF": ref,
        "GITHUB_REF_NAME": ref.removeprefix("refs/heads/"),
        "GITHUB_SHA": git(workspace, "rev-parse", "HEAD"),
        "GITHUB_REPOSITORY": "octo/shop",
        "GITHUB_ACTOR": "octocat",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_RUN_ID": "42",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_WORKSPACE": str(workspace),
        "HOSTHERD_TEST_PORTAL": fake.url + API,
        "HOSTHERD_TEST_WAIT_SECONDS": "1",
    }
    fake.scenario.commit = env["GITHUB_SHA"]  # as GitHub's token names it
    if with_token:
        env["ACTIONS_ID_TOKEN_REQUEST_URL"] = f"{fake.url}/oidc?api-version=2.0"
        env["ACTIONS_ID_TOKEN_REQUEST_TOKEN"] = REQUEST_TOKEN
    run = run_action(workspace, runner_temp, env, inputs={"site": site})
    print(run.log)  # shown by pytest when a test fails
    return run


def packed(workspace: Path) -> dict[str, bytes]:
    with tarfile.open(workspace.parent / "runner-temp" / "hostherd" / "site.tar.gz") as archive:
        return {
            member.name.removeprefix("./"): archive.extractfile(member).read()
            for member in archive.getmembers()
            if member.isfile()
        }


def stamp(workspace: Path) -> dict:
    return json.loads(packed(workspace)[".well-known/hostherd.json"])


def test_a_push_on_a_connected_branch_uploads_and_waits_until_live(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal(environment="staging")
    run = act(workspace, "push", "staging", fake)
    assert run.code == 0

    seen = fake.seen
    assert seen.audiences and set(seen.audiences) == {AUDIENCE}
    [(release_id, release)] = seen.releases.items()
    assert RELEASE_ID.fullmatch(release_id)
    commit = git(workspace, "rev-parse", "HEAD")
    assert release["commit"] == commit and release_id.endswith(commit[:7])
    assert release["message"] == COMMIT_MESSAGE
    assert release["actor"] == "octocat"
    assert release["run"] == "https://github.com/octo/shop/actions/runs/42/attempts/1"
    assert release["config"] == {
        "build": {"command": "npm ci && npm run build", "output": "dist", "node": "24"},
        "serve": {"single_page_app": True, "not_found": None, "immutable": ["/assets/*"]},
    }
    archive = (workspace.parent / "runner-temp" / "hostherd" / "site.tar.gz").read_bytes()
    assert seen.uploads[release_id] == archive
    assert seen.upload_headers[release_id]["content-type"] == "application/gzip"
    assert "authorization" not in seen.upload_headers[release_id]

    signed_url = f"{fake.url}/storage/{release_id}?{SIGNATURE}"
    assert run.log.count(signed_url) == 1 and run.log.count(SIGNATURE) == 2
    publish_log = run.log.split("-- Publish\n")[1]
    assert publish_log.startswith(f"::add-mask::{signed_url}\n::add-mask::{SIGNATURE}\n")

    paths = [path for _, path in seen.calls if path != "/oidc"]
    assert paths[:4] == [
        f"{API}/target",
        f"{API}/releases",
        f"/storage/{release_id}",
        f"{API}/releases/{release_id}/uploaded",
    ]
    assert seen.polls >= 2

    site = packed(workspace)
    assert b'data-api="https://staging-api.shop.example"' in site["index.html"]
    assert stamp(workspace) == {"release": release_id, "commit": commit, "environment": "staging"}
    assert run.used == [{"uses": SETUP_NODE, "with": {"node-version": "24", "node-version-file": ""}}]
    assert "staging is live" in run.summary and "https://staging.shop.example" in run.summary


def test_a_site_no_domain_points_to_yet_goes_live_without_an_address(site_repository, portal):
    workspace = site_repository("vite")
    run = act(workspace, "push", "staging", portal(environment="staging", no_domain=True))
    assert run.code == 0
    assert "This run publishes shop to staging: no address until a domain points to its server" in run.log
    assert "Live: r" in run.log and "It has no address until a domain points to its server." in run.log
    assert "| staging | none yet |" in run.summary


def test_a_branch_that_isnt_connected_builds_as_production_and_uploads_nothing(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal(connected=False)
    run = act(workspace, "push", "feature/hero", fake)
    assert run.code == 0
    assert fake.seen.releases == {}
    assert NOT_CONNECTED in run.summary and "Built and checked" in run.summary
    assert b'data-api="https://api.shop.example"' in packed(workspace)["index.html"]
    assert stamp(workspace)["environment"] == ""


def test_a_pull_request_builds_and_checks_without_asking_hostherd(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal()
    # Like a fork's pull request: GitHub gives it no token.
    run = act(workspace, "pull_request", "", fake, with_token=False)
    assert run.code == 0
    assert fake.seen.calls == []
    assert "Pull requests are built and checked only" in run.summary


def test_a_fork_builds_and_checks_only(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal()
    run = act(workspace, "push", "main", fake, fork=True)
    assert run.code == 0
    assert fake.seen.calls == []
    assert "fork" in run.summary


def test_a_failed_release_fails_the_run_with_the_servers_reason(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal(outcome="failed")
    run = act(workspace, "push", "staging", fake)
    assert run.code == 1
    assert f"couldn't put {next(iter(fake.seen.releases))} live: {FAILED_REASON}" in run.log
    assert "Wait until it is live failed" in run.log


def test_a_refused_token_fails_the_run_with_hostherds_message(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal(refuse_token=True)
    run = act(workspace, "push", "staging", fake)
    assert run.code == 1
    assert "HostHerd didn't accept GitHub's proof" in run.log and REFUSED_TOKEN in run.log
    assert "Ask HostHerd where this branch publishes failed" in run.log
    assert fake.seen.releases == {}


def test_a_busy_portal_while_waiting_is_polled_again(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal(busy_polls=2)
    run = act(workspace, "push", "staging", fake)
    assert run.code == 0
    assert fake.seen.polls == 4
    assert "staging is live" in run.summary


def test_a_release_that_never_goes_live_times_out_with_a_message(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal(outcome="never")
    run = act(workspace, "push", "staging", fake)
    assert run.code == 1
    assert "is uploaded, but HostHerd's server didn't put it live" in run.log
    assert "its state: uploaded" in run.log
    assert fake.seen.polls > 1


@pytest.mark.parametrize(
    "site, problem",
    [("", "The workflow gives no site id."), ("<your site id>", "gives '<your site id>', which is not a site id")],
)
def test_a_missing_or_malformed_site_id_fails_even_a_pull_request(site_repository, portal, site, problem):
    workspace = site_repository("vite")
    fake = portal()
    run = act(workspace, "pull_request", "", fake, with_token=False, site=site)
    assert run.code == 1
    assert problem in run.log
    assert "It is on the site's page in HostHerd's portal" in run.log
    assert fake.seen.calls == []


def test_a_site_id_hostherd_doesnt_know_for_this_repository_says_which(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal()
    run = act(workspace, "push", "staging", fake, site=OTHER_SITE)
    assert run.code == 1
    assert f"::error::There is no site {OTHER_SITE} for octo/shop. Check the site: id in the workflow" in run.log


def test_a_failed_upload_never_shows_the_signed_address(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal(refuse_upload=True)
    run = act(workspace, "push", "staging", fake)
    assert run.code == 1
    assert "The upload to HostHerd's storage failed (HTTP Error 403" in run.log
    signed_url = f"{fake.url}/storage/{next(iter(fake.seen.releases))}?{SIGNATURE}"
    assert run.log.count(signed_url) == 1 and run.log.count(SIGNATURE) == 2
    assert run.log.index("::add-mask::") < run.log.index("::error::")


@pytest.mark.parametrize(
    "refusal, hint",
    [
        ((409, "newer_release", NEWER_RELEASE), "Nothing changed: a later run of this branch published first"),
        ((409, "too_many_uploads", TOO_MANY_UPLOADS), "Let the other runs of this branch finish"),
        ((403, "branch_not_connected", "staging isn't connected."), "Connect this branch to an environment"),
        ((403, "a_reason_from_the_future", "Something new happened."), ""),
    ],
)
def test_a_refused_release_ends_red_with_hostherds_message_and_a_hint(site_repository, portal, refusal, hint):
    workspace = site_repository("vite")
    fake = portal(refuse_release=refusal)
    run = act(workspace, "push", "staging", fake)
    assert run.code == 1
    assert f"::error::{refusal[2]} {hint}".strip() in run.log
    assert "Publish failed" in run.log
    assert fake.seen.uploads == {}


def test_a_busy_portal_is_asked_again_with_backoff(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal(busy_target=2)
    run = act(workspace, "push", "staging", fake)
    assert run.code == 0
    assert fake.seen.targets == 3
    assert run.log.count("HostHerd is busy (503); asking again") == 2


def test_a_portal_busy_past_the_deadline_fails_with_a_message(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal(busy_target=1000)
    run = act(workspace, "push", "staging", fake)
    assert run.code == 1
    assert "::error::Restarting. HostHerd stayed unavailable for 1 seconds." in run.log
    assert fake.seen.releases == {}


def test_a_nextjs_app_with_a_server_fails_before_anything_else(site_repository, portal):
    workspace = site_repository("nextjs-server")
    fake = portal()
    run = act(workspace, "push", "main", fake)
    assert run.code == 1
    assert "This Next.js app has no output: 'export' in its next.config" in run.log
    assert "needs a server running all the time" in run.log
    assert "Read the site's settings failed" in run.log
    assert fake.seen.calls == []


def test_a_push_without_the_id_token_permission_says_what_to_add(site_repository, portal):
    workspace = site_repository("vite")
    fake = portal()
    run = act(workspace, "push", "main", fake, with_token=False)
    assert run.code == 1
    assert "add id-token: write under permissions:" in run.log
    assert fake.seen.calls == []


def test_plain_html_is_published_as_committed_without_node(site_repository, portal):
    workspace = site_repository("plain-html")
    fake = portal(environment="production")
    run = act(workspace, "push", "main", fake)
    assert run.code == 0
    assert run.used == []
    assert sorted(packed(workspace)) == [
        ".well-known/hostherd.json",
        "404.html",
        "about.html",
        "css/site.css",
        "index.html",
    ]
    [release] = fake.seen.releases.values()
    assert release["config"] == {
        "build": {"command": None, "output": ".", "node": None},
        "serve": {"single_page_app": False, "not_found": "/404.html", "immutable": []},
    }
    assert "production is live" in run.summary


def test_a_detected_framework_sends_its_404_page_and_fingerprinted_folder(site_repository, portal):
    workspace = site_repository("astro")
    fake = portal(environment="production")
    run = act(workspace, "push", "main", fake)
    assert run.code == 0
    [release] = fake.seen.releases.values()
    assert release["config"] == {
        "build": {"command": "npm ci && npm run build", "output": "dist", "node": "24"},
        "serve": {"single_page_app": False, "not_found": "/404.html", "immutable": ["/_astro/*"]},
    }


@pytest.mark.parametrize("held_from", ["uploaded", "poll"])
def test_a_held_environment_ends_green_with_a_notice(site_repository, portal, held_from):
    workspace = site_repository("vite")
    fake = portal(outcome="never", held=held_from)
    run = act(workspace, "push", "staging", fake)
    assert run.code == 0
    held = (
        f"This environment is held at {HELD_AT['release']} since {HELD_AT['since']}; "
        "this release goes live when someone resumes it in the portal."
    )
    assert f"::notice::{held}" in run.log
    assert held in run.summary
    if held_from == "uploaded":
        assert "-- Wait until it is live: skipped" in run.log
        assert fake.seen.polls == 0
    else:
        assert fake.seen.polls == 1


@pytest.mark.parametrize("site", ["astro", "nextjs-export", "create-react-app", "sveltekit", "vite", "plain-html"])
def test_every_sample_site_builds_and_passes_the_checks(site, site_repository, portal):
    workspace = site_repository(site)
    run = act(workspace, "pull_request", "", portal(), with_token=False)
    assert run.code == 0
    assert "index.html" in packed(workspace)
