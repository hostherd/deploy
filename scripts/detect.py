"""Work out how to build a repository that hostherd.yaml doesn't (fully) describe."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_NODE = 24
# Files that pin the project's Node.js version, as actions/setup-node reads them.
NODE_FILES = (".nvmrc", ".node-version")
LOCKFILES = {
    "package-lock.json": "npm",
    "npm-shrinkwrap.json": "npm",
    "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "yarn",
}
INSTALL = {
    # (with a lockfile, without one)
    "npm": ("npm ci", "npm install"),
    "pnpm": ("pnpm install --frozen-lockfile", "pnpm install"),
    "yarn": ("yarn install --frozen-lockfile", "yarn install"),
}
NEXT_CONFIGS = ("next.config.js", "next.config.mjs", "next.config.cjs", "next.config.ts", "next.config.mts")
NEXT_EXPORT = re.compile(r"""output\s*:\s*["'`]export["'`]""")
ASTRO_SERVER_ADAPTERS = {"@astrojs/node", "@astrojs/vercel", "@astrojs/netlify", "@astrojs/cloudflare"}
EXAMPLE = """version: 1
build:
  command: npm ci && npm run build   # how to build the site
  output: dist                       # the folder the build writes"""


class CannotTell(Exception):
    """The repository doesn't say how to build it; the message says what to write."""


@dataclass(frozen=True)
class Framework:
    name: str
    package: str  # the dependency that gives it away
    output: str
    immutable: tuple[str, ...]  # where its build puts files named after their content
    builds_with_vite: bool = False


NEXT = Framework("Next.js", "next", "out", ("/_next/static/*",))
ASTRO = Framework("Astro", "astro", "dist", ("/_astro/*",), builds_with_vite=True)
SVELTEKIT = Framework("SvelteKit", "@sveltejs/kit", "build", ("/_app/immutable/*",), builds_with_vite=True)
CREATE_REACT_APP = Framework("Create React App", "react-scripts", "build", ("/static/*",))
VITE = Framework("Vite", "vite", "dist", ("/assets/*",))
FRAMEWORKS = (NEXT, ASTRO, SVELTEKIT, CREATE_REACT_APP, VITE)
# "." publishes the repository's files as they are.
PLAIN_HTML = Framework("plain HTML, published as it is", "", ".", ())


def needs_hostherd_yaml(reason: str) -> CannotTell:
    return CannotTell(
        f"{reason}\n\nTell HostHerd how in a hostherd.yaml at the repository's root, e.g.:\n\n{EXAMPLE}"
    )


def needs_server(why: str, to_make_it_static: str) -> CannotTell:
    return CannotTell(
        f"{why}, so it needs a server running all the time. HostHerd publishes static sites only "
        f"for now; sites with a server are coming. {to_make_it_static}"
    )


def package_json(root: Path) -> dict | None:
    path = root / "package.json"
    if not path.is_file():
        return None
    try:
        package = json.loads(path.read_text())
    except ValueError as invalid:
        raise CannotTell(f"package.json is not valid JSON: {invalid}.") from invalid
    if not isinstance(package, dict):
        raise CannotTell("package.json must hold a JSON object.")
    return package


def dependencies(package: dict) -> set[str]:
    names = set()
    for field in ("dependencies", "devDependencies"):
        if isinstance(package.get(field), dict):
            names.update(package[field])
    return names


def checked(framework: Framework, root: Path, deps: set[str]) -> Framework:
    """The framework, if it builds a static site as it is set up here."""
    if framework is NEXT:
        configs = [root / name for name in NEXT_CONFIGS if (root / name).is_file()]
        if not any(NEXT_EXPORT.search(path.read_text()) for path in configs):
            raise needs_server(
                "This Next.js app has no output: 'export' in its next.config",
                "If it uses no server features, add output: 'export' to next.config (and "
                "images: { unoptimized: true } if it uses next/image): it then builds into out/.",
            )
    if framework is SVELTEKIT and "@sveltejs/adapter-static" not in deps:
        raise needs_server(
            "This SvelteKit app doesn't use @sveltejs/adapter-static",
            "To publish it as a static site, install @sveltejs/adapter-static and use it in "
            "svelte.config.js: it then builds into build/.",
        )
    if framework is ASTRO and deps & ASTRO_SERVER_ADAPTERS:
        adapter = sorted(deps & ASTRO_SERVER_ADAPTERS)[0]
        raise needs_server(
            f"This Astro site uses the server adapter {adapter}",
            "Remove the adapter to build a static site into dist/.",
        )
    if framework is VITE and not (root / "index.html").is_file():
        raise needs_hostherd_yaml(
            "This project uses Vite but has no index.html at its root, so it is probably built "
            "by a framework HostHerd doesn't recognise (Remix, Nuxt, VitePress...)."
        )
    return framework


def framework_of(root: Path) -> Framework:
    package = package_json(root)
    if package is None:
        if (root / "index.html").is_file():
            return PLAIN_HTML
        raise needs_hostherd_yaml(
            "HostHerd can't tell how to build this site: its root has no package.json and no index.html."
        )
    deps = dependencies(package)
    found = [framework for framework in FRAMEWORKS if framework.package in deps]
    if VITE in found and any(framework.builds_with_vite for framework in found):
        found.remove(VITE)
    if not found:
        known = ", ".join(framework.name for framework in FRAMEWORKS)
        raise needs_hostherd_yaml(
            f"HostHerd can't tell how to build this site: package.json lists none of {known}."
        )
    if len(found) > 1:
        names = " and ".join(f"{framework.name} ({framework.package})" for framework in found)
        raise needs_hostherd_yaml(
            f"HostHerd can't tell how to build this site: package.json lists both {names}."
        )
    return checked(found[0], root, deps)


def package_manager_of(root: Path, package: dict) -> tuple[str, bool]:
    """(npm, pnpm or yarn, whether it has a lockfile)."""
    found = {manager for name, manager in LOCKFILES.items() if (root / name).is_file()}
    declared = str(package.get("packageManager", "")).split("@")[0]
    if declared in INSTALL and (not found or declared in found):
        return declared, declared in found
    if len(found) == 1:
        return found.pop(), True
    if not found:
        return "npm", False
    raise needs_hostherd_yaml(
        f"The repository has lockfiles of {' and '.join(sorted(found))}: delete the ones you "
        "don't use, or set build.command."
    )


def build_command(root: Path) -> str:
    """Install and build with the project's package manager; "" if it has no build script."""
    package = package_json(root)
    if package is None:
        return ""
    scripts = package.get("scripts")
    if not isinstance(scripts, dict) or "build" not in scripts:
        return ""
    manager, has_lockfile = package_manager_of(root, package)
    install = INSTALL[manager][0 if has_lockfile else 1]
    return f"{install} && {manager} run build"


def uses_corepack(root: Path) -> bool:
    """pnpm and yarn come through Node.js's corepack."""
    if (root / "pnpm-lock.yaml").is_file() or (root / "yarn.lock").is_file():
        return True
    package = package_json(root) or {}
    return str(package.get("packageManager", "")).startswith(("pnpm@", "yarn@"))


def node_of(root: Path) -> tuple[int | None, str]:
    """(the Node.js major version if known, the file that pins it, or "")."""
    for name in NODE_FILES:
        path = root / name
        if path.is_file():
            pinned = re.match(r"v?(\d+)", path.read_text().strip())
            return (int(pinned[1]) if pinned else None), name
    return DEFAULT_NODE, ""


def settle_build(chosen: dict, root: Path) -> tuple[dict, Framework | None]:
    """hostherd.yaml's build settings, with the ones it leaves out detected, and the framework
    detected, if the file left the output folder to detection."""
    command = chosen.get("command")
    output = chosen.get("output")
    framework = None
    how = "as hostherd.yaml says"
    if output is None:
        framework = framework_of(root)
        output = framework.output
        how = f"{framework.name} (detected)"
    output = output if output == "." else output.strip("/")
    if command is None and output != ".":
        command = build_command(root)
        if not command and "output" not in chosen:
            raise needs_hostherd_yaml(
                f"This looks like {framework.name}, but package.json has no \"build\" script. Add one "
                "(e.g. \"build\": \"vite build\"), or set build.command."
            )
    command = command or ""
    if "node" in chosen:
        node, node_file = chosen["node"], ""
    else:
        node, node_file = node_of(root)
    if not command:
        node, node_file = None, ""
    build = {"command": command, "output": output, "node": node, "node_file": node_file, "how": how}
    return build, framework
