"""Read hostherd.yaml (already turned into JSON by yq), check it, and settle how to build and serve.

Usage: read_config.py <hostherd.json, or "" when the repository has no hostherd.yaml>
Run from the repository's root. Writes the settings to <work folder>/settings.json and
the build's step outputs. Exits 1 with one ::error line per problem, in plain words.
"""

import json
import re
import sys
from pathlib import Path

import detect
from runner import error, set_outputs, work_folder

ENVIRONMENT = re.compile(r"[a-z](?:[a-z0-9-]{0,18}[a-z0-9])?")
VARIABLE = re.compile(r"[A-Z_][A-Z0-9_]{0,99}")
PAGE = re.compile(r"/[A-Za-z0-9._~/-]*\.html")
PATTERN = re.compile(r"/[A-Za-z0-9._~/-]*\*?")
NODE_VERSIONS = range(20, 27)
KNOWN = {
    "": {"version", "build", "serve", "environments"},
    "build": {"command", "output", "node"},
    "serve": {"not_found", "single_page_app", "immutable"},
    "environment": {"env"},
}
# Keys of the first draft of this file, which now live in HostHerd's portal.
MOVED_TO_PORTAL = {"account", "site", "branch", "domains"}
# Keys for sites with a server, which HostHerd doesn't run yet.
COMING_WITH_SERVERS = {"services"}
# Names that only a secret has; public keys and tokens (VITE_MAPBOX_TOKEN) are fine.
SECRET_HINT = re.compile(r"SECRET|PASSWORD|PRIVATE")
# Search engines list only the environment named production; these mean it too.
PRODUCTION_LOOKALIKES = {"prod", "prd", "live", "main", "master", "www", "public", "release"}
DOCS = "https://github.com/hostherd/deploy#hostherdyaml"


def output_problem(output) -> str:
    if not isinstance(output, str) or not output.strip():
        return "build.output: the folder the build writes, e.g. dist."
    if output == ".":
        return ""
    if output.startswith("/") or ".." in output.split("/") or output.strip("./") == "":
        return (
            f"build.output: '{output}' must be a folder inside the repository, "
            "relative to its root, e.g. dist. Use . alone for the repository's files as they are."
        )
    return ""


def problems_in(config) -> list[str]:
    if not isinstance(config, dict):
        return ["hostherd.yaml must be a set of keys (version, build, serve, environments)."]
    found = []

    def unknown(section: str, value: dict, where: str) -> None:
        for key in sorted(set(value) - KNOWN[section]):
            if key in MOVED_TO_PORTAL:
                found.append(
                    f"{where}: remove '{key}'. Sites, branches and domains are set in "
                    "HostHerd's portal, not in this file."
                )
                continue
            if key in COMING_WITH_SERVERS:
                found.append(
                    f"{where}: remove '{key}'. HostHerd publishes static sites only for now; sites with a "
                    "server, and the services they ask for here (Postgres, MariaDB, Valkey), are coming."
                )
                continue
            allowed = ", ".join(sorted(KNOWN[section]))
            found.append(f"{where}: unknown key '{key}'. Allowed here: {allowed}.")

    unknown("", config, "hostherd.yaml")
    if config.get("version") != 1:
        found.append("version: must be 1. Start the file with the line: version: 1")

    build = config.get("build", {})
    if not isinstance(build, dict):
        found.append("build: must be a set of keys (command, output, node).")
        build = {}
    else:
        unknown("build", build, "build")
    command = build.get("command")
    if command is not None and (not isinstance(command, str) or not command.strip()):
        found.append("build.command: the command that builds the site, e.g. npm ci && npm run build.")
    if "output" in build:
        problem = output_problem(build["output"])
        if problem:
            found.append(problem)
        elif build["output"] == "." and command is not None:
            found.append(
                "build.output: . publishes the repository's files as they are, without a build. "
                "Remove build.command, or set build.output to the folder the build writes."
            )
    node = build.get("node")
    if node is not None and (isinstance(node, bool) or not isinstance(node, int) or node not in NODE_VERSIONS):
        found.append(
            f"build.node: a Node.js major version from {NODE_VERSIONS.start} to "
            f"{NODE_VERSIONS.stop - 1}, e.g. {detect.DEFAULT_NODE}."
        )

    serve = config.get("serve", {})
    if not isinstance(serve, dict):
        found.append("serve: must be a set of keys (not_found, single_page_app, immutable).")
        serve = {}
    else:
        unknown("serve", serve, "serve")
    not_found = serve.get("not_found")
    if not_found is not None and (not isinstance(not_found, str) or not PAGE.fullmatch(not_found)):
        found.append("serve.not_found: a page of the built site, starting with /, e.g. /404.html.")
    if not isinstance(serve.get("single_page_app", False), bool):
        found.append("serve.single_page_app: true or false.")
    immutable = serve.get("immutable", [])
    if (
        not isinstance(immutable, list)
        or len(set(map(str, immutable))) != len(immutable)
        or not all(isinstance(p, str) and PATTERN.fullmatch(p) and p != "/*" for p in immutable)
    ):
        found.append(
            "serve.immutable: a list of paths whose files change name when their content "
            "changes, e.g. [/assets/*]. Never /* : pages must not be cached for a year."
        )

    environments = config.get("environments", {})
    if not isinstance(environments, dict):
        found.append("environments: names of environments, each with its env, e.g. production: {env: {...}}.")
        environments = {}
    for name, environment in environments.items():
        where = f"environments.{name}"
        if not ENVIRONMENT.fullmatch(name):
            found.append(
                f"{where}: an environment's name is lowercase letters, digits and dashes, "
                "not ending in a dash, e.g. production or staging, as in HostHerd's portal."
            )
        elif name in PRODUCTION_LOOKALIKES:
            found.append(
                f"{where}: call it production. Only the environment named production is "
                "listed by search engines; every other one is hidden from them."
            )
        if not isinstance(environment, dict):
            found.append(f"{where}: needs env, the values its build reads.")
            continue
        unknown("environment", environment, where)
        env = environment.get("env")
        if not isinstance(env, dict):
            found.append(f"{where}.env: names and values, e.g. VITE_API_URL: https://api.example.com.")
            continue
        for variable, value in env.items():
            if not VARIABLE.fullmatch(variable):
                found.append(f"{where}.env: '{variable}' must be in capitals, digits and _.")
            elif SECRET_HINT.search(variable):
                found.append(
                    f"{where}.env: '{variable}' looks like a secret. Everything a static site's "
                    "build reads ends up public in its files: keep secrets out of it."
                )
            if not isinstance(value, (str, int, float)) or isinstance(value, bool):
                found.append(f"{where}.env.{variable}: a text value; quote it, e.g. \"true\".")
            elif "\n" in str(value):
                found.append(f"{where}.env.{variable}: one line only.")
    return found


def settled(config: dict, root: Path) -> dict:
    """The file's settings, with what it leaves out detected or defaulted. Raises detect.CannotTell.
    serve.not_found stays None when the file has none: the built site may have a 404.html."""
    build, framework = detect.settle_build(config.get("build", {}), root)
    serve = config.get("serve", {})
    immutable = serve.get("immutable")
    if immutable is None:
        immutable = list(framework.immutable) if framework else []
    settings_serve = {
        "single_page_app": serve.get("single_page_app", False),
        "not_found": serve.get("not_found"),
        "immutable": immutable,
    }
    environments = {
        name: {variable: str(value) for variable, value in environment["env"].items()}
        for name, environment in config.get("environments", {}).items()
    }
    return {"build": build, "serve": settings_serve, "environments": environments}


def main() -> int:
    root = Path.cwd()
    file_json = sys.argv[1] if len(sys.argv) > 1 else ""
    if not file_json:
        for name in ("hostherd.yml", "HostHerd.yaml", ".hostherd.yaml"):
            if (root / name).exists():
                error(f"Rename {name} to hostherd.yaml: HostHerd reads only that name.", file=name)
                return 1
    config = {}
    if file_json:
        text = Path(file_json).read_text().strip()
        config = json.loads(text) if text else None
        problems = problems_in(config)
        for problem in problems:
            error(problem, file="hostherd.yaml")
        if problems:
            print(f"hostherd.yaml has {len(problems)} problem(s). The reference: {DOCS}")
            return 1
    try:
        settings = settled(config, root)
    except detect.CannotTell as cannot:
        error(str(cannot), file="hostherd.yaml")
        return 1
    (work_folder() / "settings.json").write_text(json.dumps(settings, indent=2))

    build = settings["build"]
    set_outputs(
        needs_node="true" if build["command"] else "false",
        node=str(build["node"] or "") if not build["node_file"] else "",
        node_file=build["node_file"],
        corepack="true" if detect.uses_corepack(root) else "false",
        not_found=settings["serve"]["not_found"] or "",
    )
    print(f"How this site builds: {build['how']}.")
    if build["command"]:
        node = f"the version in {build['node_file']}" if build["node_file"] else build["node"]
        print(f"Build command: {build['command']} (Node.js {node}). Output: {build['output']}/")
    if settings["serve"]["immutable"] and "immutable" not in config.get("serve", {}):
        print(f"Cached for a year (named after their content): {', '.join(settings['serve']['immutable'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
