"""Write the settings HostHerd's portal gets with the release: build and serve, every key set.

Usage: release_config.py <site folder>
Run after the build and the checks. Reads <work folder>/settings.json, writes <work folder>/config.json.
"""

import json
import sys
from pathlib import Path

from runner import work_folder

DETECTED_NOT_FOUND = "/404.html"


def release_config(settings: dict, site: Path) -> dict:
    build, serve = settings["build"], settings["serve"]
    not_found = serve["not_found"]
    if not_found is None and (site / DETECTED_NOT_FOUND.lstrip("/")).is_file():
        not_found = DETECTED_NOT_FOUND
    return {
        "build": {
            "command": build["command"] or None,
            "output": build["output"],
            # The portal takes the version as text, as a version file would give it: "24".
            "node": None if build["node"] is None else str(build["node"]),
        },
        "serve": {
            "single_page_app": serve["single_page_app"],
            "not_found": not_found,
            "immutable": serve["immutable"],
        },
    }


def main() -> int:
    settings = json.loads((work_folder() / "settings.json").read_text())
    config = release_config(settings, Path(sys.argv[1]))
    (work_folder() / "config.json").write_text(json.dumps(config, indent=2))
    print(f"How HostHerd serves it: {json.dumps(config['serve'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
