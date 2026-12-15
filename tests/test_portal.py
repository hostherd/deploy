"""The portal client: only a local test can replace the real portal, and failures read plainly."""

import pytest
from portal import PORTAL, NoToken, PortalError, explained, held_message, portal_url


def test_the_real_portal_is_the_default(monkeypatch):
    monkeypatch.delenv("HOSTHERD_TEST_PORTAL", raising=False)
    assert portal_url() == "https://app.hostherd.com/api/deploy/v1" == PORTAL


def test_a_local_test_portal_is_accepted(monkeypatch):
    monkeypatch.setenv("HOSTHERD_TEST_PORTAL", "http://127.0.0.1:8123/api/deploy/v1/")
    assert portal_url() == "http://127.0.0.1:8123/api/deploy/v1"


@pytest.mark.parametrize(
    "override",
    ["https://evil.example/api/deploy/v1", "http://127.0.0.1.evil.example/", "http://localhost:8123/"],
)
def test_any_other_portal_stops_the_run(monkeypatch, override):
    monkeypatch.setenv("HOSTHERD_TEST_PORTAL", override)
    with pytest.raises(SystemExit, match="is for HostHerd's own tests"):
        portal_url()


def test_a_missing_site_names_the_repository_and_what_to_do(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "octo/shop")
    message = explained(PortalError(404, "No site for repository 123."))
    assert message.startswith("HostHerd has no site for octo/shop. Add it in HostHerd's portal")
    assert message.endswith("HostHerd says: No site for repository 123.")


def test_no_token_says_which_permission_to_add():
    assert "add id-token: write under permissions:" in explained(NoToken())


def test_an_unexpected_status_says_to_retry_then_write_to_support():
    message = explained(PortalError(502, ""))
    assert message.startswith("HostHerd answered 502. Run the workflow again")
    assert "support@hostherd.com" in message


def test_a_held_environment_is_said_plainly_and_only_for_an_uploaded_release():
    held = {"release": "r261201090000-0ld0000", "since": "2026-12-01T09:00:00Z"}
    assert held_message({"state": "uploaded", "held": held}) == (
        "This environment is held at r261201090000-0ld0000 since 2026-12-01T09:00:00Z; "
        "this release goes live when someone resumes it in the portal."
    )
    assert held_message({"state": "uploaded", "held": None}) == ""
    assert held_message({"state": "live", "held": held}) == ""
