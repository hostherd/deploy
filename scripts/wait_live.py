"""Wait until HostHerd's server serves the release, then say where.

Usage: wait_live.py <release> <environment> <address HostHerd gave for the environment>
Exits 1 if the release fails or isn't live after about 4 minutes; 0 if its environment is held.
"""

import os
import sys
import time

from portal import BadSiteId, NoToken, Portal, PortalError, explained, held_message, patience_seconds
from runner import add_summary, error, notice, warning

POLL_SECONDS = 5
GONE_FOR_GOOD = {401, 403, 404}


def main() -> int:
    release, environment, address = sys.argv[1:4]
    wait = patience_seconds()
    poll = min(POLL_SECONDS, wait / 10)
    try:
        portal = Portal()
    except BadSiteId as failure:
        error(explained(failure))
        return 1
    deadline = time.monotonic() + wait
    state, message, last_failure = "uploaded", "", ""
    while True:
        try:
            answer = portal.call("GET", f"/releases/{release}", deadline=deadline)
            state, message, last_failure = answer.get("state", ""), answer.get("message") or "", ""
            address = answer.get("address") or address
            held = held_message(answer)
            if held:
                notice(held)
                add_summary(f"### Held\n\n{held}")
                return 0
        except PortalError as failure:
            if failure.status in GONE_FOR_GOOD:
                error(explained(failure))
                return 1
            last_failure = explained(failure)
        except NoToken as failure:
            error(explained(failure))
            return 1

        if state == "live":
            if address:
                print(f"Live: {address} serves {release}.")
            else:
                print(f"Live: {release}. It has no address until a domain points to its server.")
            if message:
                warning(message)
            add_summary(
                f"### {environment} is live\n\n| Environment | Address | Release | Commit |\n"
                f"| --- | --- | --- | --- |\n"
                f"| {environment} | {address or 'none yet'} | `{release}` | `{os.environ['GITHUB_SHA'][:7]}` |"
            )
            return 0
        if state == "failed":
            error(f"HostHerd's server couldn't put {release} live: {message or 'it gave no reason'}.")
            return 1
        if state == "replaced":
            print(f"A newer release replaced {release} before it went live; that one is published instead.")
            return 0
        if time.monotonic() >= deadline:
            break
        time.sleep(poll)

    why = f" HostHerd says: {message}" if message else ""
    if last_failure:
        why = f" The last check failed: {last_failure}"
    error(
        f"{release} is uploaded, but HostHerd's server didn't put it live within "
        f"{wait:.0f} seconds (its state: {state}).{why} Run the workflow again; if it "
        "happens again, write to support@hostherd.com with this run's link."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
