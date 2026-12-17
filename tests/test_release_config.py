"""The build and serve settings sent with a release: every key, detected after the build."""

from release_config import release_config

SETTINGS = {
    "build": {"command": "npm ci && npm run build", "output": "dist", "node": 24, "node_file": "", "how": ""},
    "serve": {"single_page_app": False, "not_found": None, "immutable": ["/_astro/*"]},
    "environments": {},
}


def test_a_404_page_in_the_built_site_becomes_not_found(tmp_path):
    (tmp_path / "404.html").write_text("<h1>Not found</h1>")
    assert release_config(SETTINGS, tmp_path) == {
        "build": {"command": "npm ci && npm run build", "output": "dist", "node": "24"},
        "serve": {"single_page_app": False, "not_found": "/404.html", "immutable": ["/_astro/*"]},
    }


def test_without_a_404_page_not_found_is_null(tmp_path):
    (tmp_path / "missing").mkdir()
    (tmp_path / "missing" / "404.html").write_text("only at the top counts")
    assert release_config(SETTINGS, tmp_path)["serve"]["not_found"] is None


def test_the_files_not_found_wins(tmp_path):
    (tmp_path / "404.html").write_text("")
    settings = {**SETTINGS, "serve": {**SETTINGS["serve"], "not_found": "/errors/missing.html"}}
    assert release_config(settings, tmp_path)["serve"]["not_found"] == "/errors/missing.html"


def test_nothing_to_build_sends_a_null_command_and_node(tmp_path):
    settings = {**SETTINGS, "build": {"command": "", "output": ".", "node": None, "node_file": "", "how": ""}}
    assert release_config(settings, tmp_path)["build"] == {"command": None, "output": ".", "node": None}
