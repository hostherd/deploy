"""Upload the packed site to HostHerd as a release of the environment this run publishes.

Usage: publish.py <release> <archive>
Run from the repository's root, after release_config.py. Creates the release, PUTs the archive
to the signed address HostHerd gives, then tells HostHerd it is uploaded. Writes the step
outputs release, and held (true when the environment is held, so there is nothing to wait for).
"""

import hashlib
import http.client
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from portal import BadSiteId, NoToken, Portal, PortalError, explained, held_message
from runner import add_summary, error, notice, set_outputs, work_folder

CHUNK = 1 << 20


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def commit_subject(commit: str) -> str:
    return subprocess.run(
        ["git", "log", "-1", "--format=%s", commit], capture_output=True, text=True, check=True
    ).stdout.strip()


def release_request(release: str, archive: Path) -> dict:
    # The portal takes it only if it is the commit GitHub's token names.
    commit = os.environ["GITHUB_SHA"]
    run = (
        f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/"
        f"{os.environ['GITHUB_RUN_ID']}/attempts/{os.environ['GITHUB_RUN_ATTEMPT']}"
    )
    return {
        "release": release,
        "commit": commit,
        "message": commit_subject(commit),
        "actor": os.environ["GITHUB_ACTOR"],
        "run": run,
        "size": archive.stat().st_size,
        "sha256": sha256_of(archive),
        "config": json.loads((work_folder() / "config.json").read_text()),
    }


def mask(url: str) -> None:
    """Anyone with the signed address can write the archive until it expires: keep it out of the logs."""
    print(f"::add-mask::{url}", flush=True)
    signature = urllib.parse.urlsplit(url).query
    if signature:
        print(f"::add-mask::{signature}", flush=True)


def upload(archive: Path, target: dict) -> None:
    """PUT to the signed address: no HostHerd token goes there."""
    headers = {**target.get("headers", {}), "Content-Length": str(archive.stat().st_size)}
    with open(archive, "rb") as file:
        request = urllib.request.Request(target["url"], data=file, method=target.get("method", "PUT"), headers=headers)
        with urllib.request.urlopen(request, timeout=120):
            pass


def main() -> int:
    release, archive = sys.argv[1], Path(sys.argv[2])
    try:
        portal = Portal()
        created = portal.call("POST", "/releases", release_request(release, archive))
        mask(created["upload"]["url"])
        print(f"HostHerd created release {created['id']}; uploading {archive.stat().st_size:,} bytes.", flush=True)
        upload(archive, created["upload"])
        uploaded = portal.call("POST", f"/releases/{created['id']}/uploaded")
    except (BadSiteId, NoToken, PortalError) as failure:
        error(explained(failure))
        return 1
    except (OSError, http.client.HTTPException) as failure:
        error(
            f"The upload to HostHerd's storage failed ({failure}). Run the workflow again; if it keeps "
            "failing, write to support@hostherd.com with this run's link."
        )
        return 1
    print(f"Uploaded release {created['id']}.")
    held = held_message(uploaded)
    if held:
        notice(held)
        add_summary(f"### Held\n\n{held}")
    set_outputs(release=created["id"], held="true" if held else "false")
    return 0


if __name__ == "__main__":
    sys.exit(main())
