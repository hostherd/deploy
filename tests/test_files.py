"""action.yml, the customer's workflow and the README hold together, and the scripts need nothing
beyond Python's standard library. (No actionlint here: these check what it would.)"""

import ast
import re
import sys

import yaml
from conftest import ROOT

ACTION = yaml.safe_load((ROOT / "action.yml").read_text())
STEPS = ACTION["runs"]["steps"]
WORKFLOW_TEXT = (ROOT / "workflow" / "hostherd.yml").read_text()
# PyYAML reads YAML 1.1, where the key on: is the boolean true; GitHub reads YAML 1.2.
WORKFLOW = {("on" if key is True else key): value for key, value in yaml.safe_load(WORKFLOW_TEXT).items()}
SCRIPTS = ROOT / "scripts"
PINNED = re.compile(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}")
SETUP_NODE = "actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce"
CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"


def test_the_action_is_composite_and_describes_itself():
    assert ACTION["runs"]["using"] == "composite"
    assert ACTION["name"] and ACTION["description"]
    assert ACTION["inputs"].keys() == {"site"} and ACTION["inputs"]["site"]["required"] is True


def test_every_run_step_uses_bash_and_no_expression_inside_its_script():
    for step in STEPS:
        assert step.get("name"), step
        if "run" in step:
            assert step["shell"] == "bash", step["name"]
            assert "${{" not in step["run"], f"{step['name']}: pass values through env:"


def test_the_only_other_action_is_setup_node_pinned_by_commit():
    used = [step["uses"] for step in STEPS if "uses" in step]
    assert used == [SETUP_NODE]
    assert all(PINNED.fullmatch(name) for name in used)
    [setup_node] = [step for step in STEPS if "uses" in step]
    assert set(setup_node["with"]) == {"node-version", "node-version-file"}


def test_every_script_a_step_runs_exists():
    named = re.findall(r'\$GITHUB_ACTION_PATH/scripts/([\w.]+)"', "\n".join(step.get("run", "") for step in STEPS))
    assert named
    for name in named:
        assert (SCRIPTS / name).is_file(), name


def test_every_step_that_calls_hostherd_gets_the_site_id():
    for step in STEPS:
        if re.search(r"(ask_target|publish|wait_live)\.py", step.get("run", "")):
            assert step["env"]["HOSTHERD_SITE"] == "${{ inputs.site }}", step["name"]


def test_steps_only_read_outputs_of_earlier_steps():
    earlier: list[str] = []
    for step in STEPS:
        text = yaml.safe_dump({key: step.get(key) for key in ("if", "env", "with")})
        for step_id in re.findall(r"steps\.([\w-]+)\.outputs\.", text):
            assert step_id in earlier, f"{step['name']} reads {step_id}, which hasn't run yet"
        if "id" in step:
            earlier.append(step["id"])


def test_the_scripts_import_only_the_standard_library_and_each_other():
    own = {path.stem for path in SCRIPTS.glob("*.py")}
    for path in SCRIPTS.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                assert top in sys.stdlib_module_names or top in own, f"{path.name} imports {name}"


def test_the_customer_workflow_is_the_short_one():
    assert WORKFLOW["on"] == ["push", "pull_request", "workflow_dispatch"]
    assert WORKFLOW["permissions"] == {"contents": "read", "id-token": "write"}
    assert WORKFLOW["concurrency"] == {"group": "hostherd-${{ github.ref }}", "cancel-in-progress": True}
    [job] = WORKFLOW["jobs"].values()
    assert job["runs-on"] == "ubuntu-24.04"
    checkout, deploy = job["steps"]
    assert checkout == {"uses": CHECKOUT, "with": {"persist-credentials": False}}
    assert deploy["uses"].startswith("hostherd/deploy@")
    assert deploy["with"] == {"site": "<your site id>"}
    assert len(WORKFLOW_TEXT.splitlines()) <= 20


def test_the_readme_shows_the_workflow_as_it_is():
    assert WORKFLOW_TEXT in (ROOT / "README.md").read_text()


def test_the_license_is_mit():
    assert (ROOT / "LICENSE").read_text().startswith("MIT License")
