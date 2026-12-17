"""Decide whether this run publishes, and ask HostHerd where to.

Usage: ask_target.py
Writes the step outputs publish (true/false), environment, address and reason (why it
only builds). Only pushes and manual runs of the repository itself may publish. Every run,
pull requests included, checks the workflow names a site id, so a wrong one shows before merging.
"""

import json
import os
import sys

from portal import BadSiteId, NoToken, Portal, PortalError, explained, site_id
from runner import error, notice, set_outputs

PUBLISHING_EVENTS = {"push", "workflow_dispatch"}


def is_fork() -> bool:
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    if not event_path or not os.path.isfile(event_path):
        return False
    with open(event_path) as file:
        repository = json.load(file).get("repository") or {}
    return bool(repository.get("fork"))


def build_only_reason(event: str) -> str:
    if event in ("pull_request", "pull_request_target"):
        return (
            "Pull requests are built and checked only: nothing was published. "
            "Merging publishes the change if its branch is connected in HostHerd."
        )
    if event not in PUBLISHING_EVENTS:
        return f"Runs started by {event} are built and checked only. Pushes and manual runs publish."
    if is_fork():
        return "This repository is a fork: it is built and checked only."
    return ""


def build_only(reason: str) -> int:
    notice(reason)
    set_outputs(publish="false", environment="", address="", reason=reason)
    return 0


def main() -> int:
    try:
        site_id()
    except BadSiteId as failure:
        error(explained(failure))
        return 1
    reason = build_only_reason(os.environ["GITHUB_EVENT_NAME"])
    if reason:
        return build_only(reason)
    try:
        target = Portal().call("POST", "/target")
    except (NoToken, PortalError) as failure:
        error(explained(failure))
        return 1
    if not target.get("connected"):
        return build_only(
            target.get("message") or "This branch isn't connected in HostHerd: it is built and checked only."
        )
    environment = target["environment"]
    address = target.get("address") or ""
    set_outputs(publish="true", environment=environment, address=address, reason="")
    where = address or "no address until a domain points to its server"
    print(f"This run publishes {target.get('site', 'the site')} to {environment}: {where}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
