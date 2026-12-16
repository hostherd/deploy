"""The portal client: only a local test can replace the real portal, and failures read plainly."""

import pytest
from portal import HINTS, PORTAL, BadSiteId, NoToken, PortalError, explained, held_message, portal_url, site_id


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


@pytest.mark.parametrize("reason", sorted(HINTS))
def test_every_known_reason_shows_hostherds_message_then_a_hint(reason):
    assert explained(PortalError(409, "Written by HostHerd.", reason)) == f"Written by HostHerd. {HINTS[reason]}"


def test_the_hint_follows_the_reason_never_the_wording():
    message = "A newer release is already published; 3 uploads in progress."
    assert explained(PortalError(409, message, "release_exists")) == f"{message} Run the workflow again."


def test_an_unknown_reason_shows_hostherds_message_alone():
    assert explained(PortalError(403, "Something new happened", "brand_new")) == "Something new happened."


def test_no_token_says_which_permission_to_add():
    assert "add id-token: write under permissions:" in explained(NoToken())


def test_an_answer_without_message_says_the_status_and_to_retry():
    message = explained(PortalError(502, ""))
    assert message.startswith("HostHerd answered 502. Run the workflow again")
    assert "support@hostherd.com" in message


def test_a_lasting_503_says_how_long_it_waited(monkeypatch):
    monkeypatch.delenv("HOSTHERD_TEST_PORTAL", raising=False)
    assert explained(PortalError(503, "Restarting")).startswith("Restarting. HostHerd stayed unavailable for 240 seconds.")


def test_a_held_environment_is_said_plainly_and_only_for_an_uploaded_release():
    held = {"release": "r261201090000-0ld0000", "since": "2026-12-01T09:00:00Z"}
    assert held_message({"state": "uploaded", "held": held}) == (
        "This environment is held at r261201090000-0ld0000 since 2026-12-01T09:00:00Z; "
        "this release goes live when someone resumes it in the portal."
    )
    assert held_message({"state": "uploaded", "held": None}) == ""
    assert held_message({"state": "live", "held": held}) == ""


@pytest.mark.parametrize("value", ["site_shop2k7qd4xa5m3e", "site_abcdefghijklmnop", " site_2222777733334444 "])
def test_a_site_id_is_site_and_16_base32_characters(monkeypatch, value):
    monkeypatch.setenv("HOSTHERD_SITE", value)
    assert site_id() == value.strip()


@pytest.mark.parametrize(
    "value",
    [
        "",
        "shop",
        "site_",
        "site_shop2k7qd4xa5m3",  # 15
        "site_shop2k7qd4xa5m3ea",  # 17
        "site_SHOP2K7QD4XA5M3E",
        "site_shop2k7qd4xa5m30",  # 0 isn't base32
        "site_shop2k7qd4xa5m38",  # nor is 8
        "site_shop2k7qd4xa5m3e\nX-Other: 1",
        "<your site id>",
    ],
)
def test_anything_else_is_not_a_site_id(monkeypatch, value):
    monkeypatch.setenv("HOSTHERD_SITE", value)
    with pytest.raises(BadSiteId, match=r"\^site_\[a-z2-7\]\{16\}\$\)\. It is on the site's page"):
        site_id()


def test_a_413_without_reason_points_at_the_limits():
    assert explained(PortalError(413, "1.2 GiB is over 1 GiB")) == (
        "1.2 GiB is over 1 GiB. The limits: https://github.com/hostherd/deploy#limits"
    )
