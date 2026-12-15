"""The checks a built site passes before it is packed, and its stamp."""

import json
import os
import sys

import check_output
import pytest
from check_output import problems_in

PRIVATE_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXk=\n-----END OPENSSH PRIVATE KEY-----\n"


@pytest.fixture
def site(tmp_path):
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<h1>Shop</h1>")
    (folder / "404.html").write_text("<h1>Not found</h1>")
    (folder / "assets" / "app-1a2b.js").write_text("console.log(1)")
    return folder


def test_a_good_site_passes(site):
    assert problems_in(site, "/404.html") == []


def test_a_missing_folder_points_at_build_output(tmp_path):
    [problem] = problems_in(tmp_path / "dist", "")
    assert "The build wrote no folder" in problem and "build.output" in problem


def test_a_site_needs_an_index_html(site):
    (site / "index.html").unlink()
    assert problems_in(site, "") == [f"'{site}' has no index.html: the home page would be missing."]


def test_the_not_found_page_must_exist(site):
    assert problems_in(site, "/missing.html") == [
        f"serve.not_found is /missing.html, but the build wrote no '{site}/missing.html'."
    ]


@pytest.mark.parametrize("name", [".env", ".env.production", ".npmrc", "id_rsa", "id_ed25519"])
def test_secret_files_are_refused(site, name):
    (site / "assets" / name).write_text("x")
    assert problems_in(site, "") == [f"'assets/{name}' must not be published: remove it from the build."]


def test_a_git_folder_is_refused(site):
    (site / ".git").mkdir()
    assert problems_in(site, "") == ["'.git' must not be published: remove it from the build."]


def test_a_private_key_is_refused_by_its_content(site):
    (site / "server.pem").write_text(PRIVATE_KEY)
    (site / "talk.key").write_bytes(b"PK\x03\x04 a Keynote file")
    (site / "certificate.pem").write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n")
    assert problems_in(site, "") == ["'server.pem' must not be published: remove it from the build."]


def test_a_link_outside_the_site_is_refused_and_one_inside_is_fine(site, tmp_path):
    (tmp_path / "secret.txt").write_text("x")
    (site / "leak.txt").symlink_to(tmp_path / "secret.txt")
    (site / "home.html").symlink_to(site / "index.html")
    assert problems_in(site, "") == ["'leak.txt' links outside the site."]


def test_too_many_files(site, monkeypatch):
    monkeypatch.setattr(check_output, "MAX_FILES", 2)
    assert problems_in(site, "") == ["The site has 3 files; at most 2 fit."]


def test_too_many_bytes(site, monkeypatch):
    monkeypatch.setattr(check_output, "MAX_BYTES", 1 << 20)
    (site / "video.mp4").write_bytes(b"\0" * (3 << 20))
    assert problems_in(site, "") == ["The site is 3 MiB; at most 1 MiB fit."]


def test_a_checked_site_is_stamped_with_its_release(site, monkeypatch):
    commit = "3efd550" + "0" * 33
    monkeypatch.setattr(sys, "argv", ["check_output.py", str(site), "", "r261215184349-3efd550", commit, "staging"])
    assert check_output.main() == 0
    stamp = json.loads((site / ".well-known" / "hostherd.json").read_text())
    assert stamp == {"release": "r261215184349-3efd550", "commit": commit, "environment": "staging"}


def test_a_failed_check_writes_no_stamp_and_reports_each_problem(site, monkeypatch, capsys):
    (site / "index.html").unlink()
    (site / ".env").write_text("x")
    monkeypatch.setattr(sys, "argv", ["check_output.py", str(site), "", "r1", "c", ""])
    assert check_output.main() == 1
    assert not os.path.exists(site / ".well-known")
    assert capsys.readouterr().out.count("::error::") == 2
