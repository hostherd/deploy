"""read_config.py's checks of hostherd.yaml and the published JSON Schema agree, case by case."""

import copy
import json

import jsonschema
import pytest
import yaml
from conftest import ROOT, SITES
from read_config import problems_in, settled

SCHEMA = json.loads((ROOT / "schema" / "hostherd-v1.json").read_text())
FILES = sorted([*(ROOT / "examples").glob("*.yaml"), *SITES.glob("*/hostherd.yaml")])

VALID = yaml.safe_load(
    """
version: 1
build:
  command: npm ci && npm run build
  output: dist
  node: 22
serve:
  single_page_app: true
  not_found: /404.html
  immutable: [/assets/*]
environments:
  production:
    env:
      VITE_BOOKING_URL: https://booking.example/plant
      VITE_RETRIES: 3
  staging:
    env:
      VITE_BOOKING_URL: https://staging.booking.example/plant
"""
)
DELETE = object()


def changed(path: str, value):
    config = copy.deepcopy(VALID)
    *parents, last = path.split(".")
    node = config
    for key in parents:
        node = node[key]
    if value is DELETE:
        del node[last]
    else:
        node[last] = value
    return config


INVALID = {
    "not a mapping": ["version", 1],
    "no version": changed("version", DELETE),
    "version 2": changed("version", 2),
    "unknown top key": changed("deploy", True),
    "account, now in the portal": changed("account", "acme"),
    "site, now in the portal": changed("site", "shop"),
    "build not a mapping": changed("build", "npm run build"),
    "empty command": changed("build.command", ""),
    "blank command": changed("build.command", "   "),
    "absolute output": changed("build.output", "/dist"),
    "output escaping": changed("build.output", "../dist"),
    "output escaping inside": changed("build.output", "site/../../dist"),
    "output ./": changed("build.output", "./"),
    "blank output": changed("build.output", "  "),
    "output . with a command": changed("build.output", "."),
    "node too old": changed("build.node", 18),
    "node too new": changed("build.node", 27),
    "node as text": changed("build.node", "22"),
    "node as true": changed("build.node", True),
    "unknown build key": changed("build.install", "npm ci"),
    "not_found without slash": changed("serve.not_found", "404.html"),
    "not_found not html": changed("serve.not_found", "/404"),
    "spa as text": changed("serve.single_page_app", "true"),
    "everything immutable": changed("serve.immutable", ["/*"]),
    "immutable without slash": changed("serve.immutable", ["assets/*"]),
    "immutable twice": changed("serve.immutable", ["/assets/*", "/assets/*"]),
    "immutable not a list": changed("serve.immutable", "/assets/*"),
    "unknown serve key": changed("serve.headers", {}),
    "environments not a mapping": changed("environments", ["production"]),
    "environment with capitals": changed("environments", {"Production": {"env": {}}}),
    "environment ending in a dash": changed("environments", {"staging-": {"env": {}}}),
    "production called prod": changed("environments", {"prod": {"env": {}}}),
    "environment not a mapping": changed("environments.staging", "staging"),
    "environment without env": changed("environments.staging", {}),
    "branch, now in the portal": changed("environments.staging.branch", "staging"),
    "domains, now in the portal": changed("environments.staging.domains", ["staging.example.com"]),
    "env not a mapping": changed("environments.staging.env", ["VITE_X=1"]),
    "secret-looking variable": changed("environments.production.env", {"VITE_STRIPE_SECRET_KEY": "x"}),
    "password variable": changed("environments.production.env", {"DB_PASSWORD": "x"}),
    "lowercase variable": changed("environments.production.env", {"vite_url": "x"}),
    "multi-line value": changed("environments.production.env", {"VITE_X": "a\nb"}),
    "boolean value": changed("environments.production.env", {"VITE_X": True}),
    "list value": changed("environments.production.env", {"VITE_X": ["a"]}),
}

ALSO_VALID = {
    "only the version": {"version": 1},
    "the repository as it is": {"version": 1, "build": {"output": "."}},
    "only a command": {"version": 1, "build": {"command": "hugo --minify"}},
    "a public token": changed("environments.production.env", {"VITE_MAPBOX_TOKEN": "pk.x"}),
    "an output with a trailing slash": changed("build.output", "web/dist/"),
}


def schema_errors(config) -> list[str]:
    return [error.message for error in jsonschema.Draft202012Validator(SCHEMA).iter_errors(config)]


def test_the_schema_is_a_valid_2020_12_schema():
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    assert SCHEMA["$id"] == "https://hostherd.com/schema/hostherd-v1.json"


@pytest.mark.parametrize("name", ["full", *ALSO_VALID])
def test_a_valid_file_passes_both(name):
    config = VALID if name == "full" else ALSO_VALID[name]
    assert problems_in(config) == []
    assert schema_errors(config) == []


@pytest.mark.parametrize("path", FILES, ids=lambda path: str(path.relative_to(ROOT)))
def test_every_example_and_sample_file_passes_both(path):
    config = yaml.safe_load(path.read_text())
    assert problems_in(config) == []
    assert schema_errors(config) == []


@pytest.mark.parametrize("name", INVALID)
def test_an_invalid_file_fails_both(name):
    config = INVALID[name]
    assert problems_in(config), f"read_config.py accepts: {name}"
    assert schema_errors(config), f"the schema accepts: {name}"


def test_each_problem_is_said_once_in_plain_words():
    assert problems_in(changed("serve.not_found", "404.html")) == [
        "serve.not_found: a page of the built site, starting with /, e.g. /404.html."
    ]


def test_keys_that_moved_to_the_portal_say_so():
    assert problems_in(changed("environments.staging.branch", "staging")) == [
        "environments.staging: remove 'branch'. Sites, branches and domains are set in "
        "HostHerd's portal, not in this file."
    ]


def test_services_say_they_come_with_sites_that_need_a_server():
    assert problems_in(changed("services", {"database": "postgres"})) == [
        "hostherd.yaml: remove 'services'. HostHerd publishes static sites only for now; sites with a "
        "server, and the services they ask for here (Postgres, MariaDB, Valkey), are coming."
    ]


def test_settings_fill_in_the_serving_defaults(tmp_path):
    (tmp_path / "index.html").write_text("<h1>Hi</h1>")
    settings = settled({"version": 1}, tmp_path)
    assert settings["serve"] == {"single_page_app": False, "not_found": None, "immutable": []}
    assert settings["environments"] == {}


@pytest.mark.parametrize(
    "site, immutable",
    [
        ("astro", ["/_astro/*"]),
        ("nextjs-export", ["/_next/static/*"]),
        ("create-react-app", ["/static/*"]),
        ("sveltekit", ["/_app/immutable/*"]),
        ("plain-html", []),
    ],
)
def test_immutable_defaults_to_the_detected_frameworks_fingerprinted_folder(site, immutable):
    path = SITES / site / "hostherd.yaml"
    config = yaml.safe_load(path.read_text()) if path.is_file() else {}
    assert settled(config, SITES / site)["serve"]["immutable"] == immutable


def test_the_files_immutable_list_wins_even_when_empty():
    config = {"version": 1, "serve": {"immutable": []}}
    assert settled(config, SITES / "astro")["serve"]["immutable"] == []


def test_a_build_output_from_the_file_detects_no_framework_so_nothing_is_immutable():
    config = {"version": 1, "build": {"output": "dist"}}
    assert settled(config, SITES / "astro")["serve"]["immutable"] == []


def test_settings_keep_the_files_choices_and_make_values_text(tmp_path):
    settings = settled(VALID, tmp_path)
    assert settings["build"] == {
        "command": "npm ci && npm run build",
        "output": "dist",
        "node": 22,
        "node_file": "",
        "how": "as hostherd.yaml says",
    }
    assert settings["serve"] == VALID["serve"]
    assert settings["environments"]["production"] == {
        "VITE_BOOKING_URL": "https://booking.example/plant",
        "VITE_RETRIES": "3",
    }
