"""How the action works out a build that hostherd.yaml doesn't (fully) describe."""

import json
from pathlib import Path

import pytest
from conftest import SITES
from detect import ASTRO, NEXT, CannotTell, build_command, framework_of, node_of, settle_build, uses_corepack

NPM_BUILD = "npm ci && npm run build"


def project(folder: Path, files: dict[str, str | dict]) -> Path:
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content) if isinstance(content, dict) else content)
    return folder


def package(*dependencies: str, build: bool = True, **fields) -> dict:
    return {
        "scripts": {"build": "x"} if build else {},
        "devDependencies": {name: "*" for name in dependencies},
        **fields,
    }


@pytest.mark.parametrize(
    "site, name, output, immutable, command",
    [
        ("vite", "Vite", "dist", ("/assets/*",), NPM_BUILD),
        ("astro", "Astro", "dist", ("/_astro/*",), NPM_BUILD),
        ("nextjs-export", "Next.js", "out", ("/_next/static/*",), NPM_BUILD),
        ("create-react-app", "Create React App", "build", ("/static/*",), NPM_BUILD),
        ("sveltekit", "SvelteKit", "build", ("/_app/immutable/*",), NPM_BUILD),
        ("plain-html", "plain HTML, published as it is", ".", (), ""),
    ],
)
def test_each_sample_site_is_recognised(site, name, output, immutable, command):
    framework = framework_of(SITES / site)
    assert (framework.name, framework.output, framework.immutable) == (name, output, immutable)
    build, detected = settle_build({}, SITES / site)
    assert (build["command"], detected) == (command, framework)


def test_nextjs_without_export_needs_a_server():
    with pytest.raises(CannotTell, match="needs a server running all the time") as raised:
        framework_of(SITES / "nextjs-server")
    assert "add output: 'export' to next.config" in str(raised.value)


def test_nextjs_export_is_found_in_a_typescript_config(tmp_path):
    project(tmp_path, {"package.json": package("next"), "next.config.ts": 'export default { output: "export" }'})
    assert framework_of(tmp_path) is NEXT


def test_sveltekit_without_the_static_adapter_needs_a_server(tmp_path):
    project(tmp_path, {"package.json": package("@sveltejs/kit", "@sveltejs/adapter-auto", "vite")})
    with pytest.raises(CannotTell, match="doesn't use @sveltejs/adapter-static"):
        framework_of(tmp_path)


def test_astro_with_a_server_adapter_needs_a_server(tmp_path):
    project(tmp_path, {"package.json": package("astro", "@astrojs/node")})
    with pytest.raises(CannotTell, match="server adapter @astrojs/node"):
        framework_of(tmp_path)


def test_astro_beats_the_vite_it_builds_with(tmp_path):
    project(tmp_path, {"package.json": package("astro", "vite")})
    assert framework_of(tmp_path) is ASTRO


def test_two_frameworks_are_ambiguous_and_the_error_says_what_to_write(tmp_path):
    project(tmp_path, {"package.json": package("next", "astro")})
    with pytest.raises(CannotTell) as raised:
        framework_of(tmp_path)
    message = str(raised.value)
    assert "lists both Next.js (next) and Astro (astro)" in message
    assert "build:\n  command: npm ci && npm run build" in message
    assert "output: dist" in message


def test_an_unknown_framework_says_what_to_write(tmp_path):
    project(tmp_path, {"package.json": package("@11ty/eleventy")})
    with pytest.raises(CannotTell, match="lists none of Next.js, Astro, SvelteKit, Create React App, Vite"):
        framework_of(tmp_path)


def test_vite_without_a_root_index_html_is_another_framework(tmp_path):
    project(tmp_path, {"package.json": package("vite", "@react-router/dev")})
    with pytest.raises(CannotTell, match="no index.html at its root"):
        framework_of(tmp_path)


def test_a_repository_with_neither_package_json_nor_index_html(tmp_path):
    project(tmp_path, {"README.md": "# Hi"})
    with pytest.raises(CannotTell, match="no package.json and no index.html"):
        framework_of(tmp_path)


def test_an_index_html_beside_a_package_json_is_not_plain_html(tmp_path):
    project(tmp_path, {"package.json": package("prettier"), "index.html": "<h1>Hi</h1>"})
    with pytest.raises(CannotTell, match="lists none of"):
        framework_of(tmp_path)


def test_invalid_package_json_is_said_plainly(tmp_path):
    project(tmp_path, {"package.json": "{ nope"})
    with pytest.raises(CannotTell, match="package.json is not valid JSON"):
        framework_of(tmp_path)


@pytest.mark.parametrize(
    "files, command",
    [
        ({"package-lock.json": "{}"}, "npm ci && npm run build"),
        ({"npm-shrinkwrap.json": "{}"}, "npm ci && npm run build"),
        ({}, "npm install && npm run build"),
        ({"pnpm-lock.yaml": ""}, "pnpm install --frozen-lockfile && pnpm run build"),
        ({"yarn.lock": ""}, "yarn install --frozen-lockfile && yarn run build"),
    ],
)
def test_the_lockfile_picks_the_package_manager(tmp_path, files, command):
    project(tmp_path, {"package.json": package("vite"), **files})
    assert build_command(tmp_path) == command


def test_package_manager_field_settles_two_lockfiles(tmp_path):
    project(
        tmp_path,
        {"package.json": package("vite", packageManager="pnpm@9.15.0"), "package-lock.json": "{}", "pnpm-lock.yaml": ""},
    )
    assert build_command(tmp_path) == "pnpm install --frozen-lockfile && pnpm run build"


def test_two_lockfiles_without_package_manager_are_ambiguous(tmp_path):
    project(tmp_path, {"package.json": package("vite"), "package-lock.json": "{}", "yarn.lock": ""})
    with pytest.raises(CannotTell, match="lockfiles of npm and yarn"):
        build_command(tmp_path)


def test_corepack_is_needed_for_pnpm_and_yarn_only(tmp_path):
    project(tmp_path, {"package.json": package("vite"), "package-lock.json": "{}"})
    assert not uses_corepack(tmp_path)
    project(tmp_path, {"yarn.lock": ""})
    assert uses_corepack(tmp_path)


@pytest.mark.parametrize(
    "files, node",
    [
        ({}, (24, "")),
        ({".nvmrc": "22\n"}, (22, ".nvmrc")),
        ({".nvmrc": "v20.18.1"}, (20, ".nvmrc")),
        ({".nvmrc": "lts/*"}, (None, ".nvmrc")),
        ({".node-version": "23.1"}, (23, ".node-version")),
    ],
)
def test_node_comes_from_the_projects_file_else_24(tmp_path, files, node):
    project(tmp_path, files)
    assert node_of(tmp_path) == node


def test_hostherd_yaml_node_beats_nvmrc(tmp_path):
    project(tmp_path, {"package.json": package("vite"), "index.html": "", ".nvmrc": "20"})
    build, _ = settle_build({"node": 22}, tmp_path)
    assert (build["node"], build["node_file"]) == (22, "")


def test_only_a_command_still_detects_the_output(tmp_path):
    project(tmp_path, {"package.json": package("astro")})
    build, framework = settle_build({"command": "npm i && npx astro build"}, tmp_path)
    assert framework is ASTRO
    assert (build["command"], build["output"], build["how"]) == ("npm i && npx astro build", "dist", "Astro (detected)")


def test_only_an_output_without_package_json_publishes_that_folder_unbuilt(tmp_path):
    build, framework = settle_build({"output": "public/"}, tmp_path)
    assert framework is None
    assert (build["command"], build["output"], build["node"]) == ("", "public", None)


def test_a_detected_framework_without_a_build_script_says_so(tmp_path):
    project(tmp_path, {"package.json": package("vite", build=False), "index.html": ""})
    with pytest.raises(CannotTell, match='This looks like Vite, but package.json has no "build" script'):
        settle_build({}, tmp_path)


def test_the_repository_as_it_is_builds_nothing_and_needs_no_node(tmp_path):
    project(tmp_path, {"package.json": package("vite"), "index.html": "", ".nvmrc": "22"})
    assert settle_build({"output": "."}, tmp_path)[0] == {
        "command": "",
        "output": ".",
        "node": None,
        "node_file": "",
        "how": "as hostherd.yaml says",
    }
