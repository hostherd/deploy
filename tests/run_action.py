"""Run action.yml's steps locally, as GitHub Actions runs a composite action, for end-to-end tests.

`uses:` steps are recorded with their inputs, not run: the sample sites build without
Node.js, through the npm and yq stand-ins in bin/. Expressions are limited to what
action.yml needs; anything else is an error, which keeps action.yml simple.
"""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

ACTION = Path(__file__).resolve().parent.parent
TOOLS = Path(__file__).resolve().parent / "bin"
EXPRESSION = re.compile(r"\$\{\{\s*(.+?)\s*\}\}")
OUTPUT_REFERENCE = re.compile(r"steps\.([\w-]+)\.outputs\.([\w-]+)")
INPUT_REFERENCE = re.compile(r"inputs\.([\w-]+)")
CONDITION = re.compile(r"steps\.([\w-]+)\.outputs\.([\w-]+) (==|!=) '([^']*)'")


@dataclass
class Run:
    code: int
    log: str
    summary: str
    outputs: dict  # step id: {name: value}
    used: list  # the uses: steps that would have run, with their inputs


def outputs_of(path: Path) -> dict:
    """name=value lines, and name<<delimiter blocks, as the runner reads $GITHUB_OUTPUT."""
    found = {}
    lines = iter(path.read_text().splitlines())
    for line in lines:
        equals, heredoc = line.find("="), line.find("<<")
        if equals >= 0 and (heredoc < 0 or equals < heredoc):
            found[line[:equals]] = line[equals + 1 :]
        elif heredoc >= 0:
            name, delimiter = line[:heredoc], line[heredoc + 2 :]
            value = []
            for value_line in lines:
                if value_line == delimiter:
                    break
                value.append(value_line)
            else:
                raise ValueError(f"{path}: {name}'s block never ends with {delimiter}")
            found[name] = "\n".join(value)
    return found


def run_action(workspace: Path, runner_temp: Path, env: dict, inputs: dict) -> Run:
    steps = yaml.safe_load((ACTION / "action.yml").read_text())["runs"]["steps"]
    outputs: dict[str, dict] = {}
    log: list[str] = []
    used: list[dict] = []
    summary = runner_temp / "summary.md"
    summary.touch()

    def value(expression: str) -> str:
        if INPUT_REFERENCE.fullmatch(expression):
            return inputs.get(expression.removeprefix("inputs."), "")
        reference = OUTPUT_REFERENCE.fullmatch(expression)
        if not reference:
            raise ValueError(f"the test runner doesn't know the expression {expression}")
        return outputs.get(reference[1], {}).get(reference[2], "")

    def substituted(text) -> str:
        return EXPRESSION.sub(lambda match: value(match[1]), str(text))

    def holds(condition: str) -> bool:
        return all(comparison_holds(part) for part in condition.split("&&"))

    def comparison_holds(comparison: str) -> bool:
        match = CONDITION.fullmatch(comparison.strip())
        if not match:
            raise ValueError(f"the test runner doesn't know the condition {comparison}")
        return (outputs.get(match[1], {}).get(match[2], "") == match[4]) == (match[3] == "==")

    def finished(code: int) -> Run:
        return Run(code, "\n".join(log), summary.read_text(), outputs, used)

    for number, step in enumerate(steps):
        if "if" in step and not holds(step["if"]):
            log.append(f"-- {step['name']}: skipped")
            continue
        if "uses" in step:
            used.append({"uses": step["uses"], "with": {k: substituted(v) for k, v in step.get("with", {}).items()}})
            log.append(f"-- {step['name']}: {step['uses']} (not run here)")
            continue
        output_file = runner_temp / f"output-{number}"
        output_file.touch()
        script = runner_temp / f"step-{number}.sh"
        script.write_text(step["run"])
        step_env = {
            **env,
            **{name: substituted(text) for name, text in step.get("env", {}).items()},
            "GITHUB_ACTION_PATH": str(ACTION),
            "GITHUB_OUTPUT": str(output_file),
            "GITHUB_STEP_SUMMARY": str(summary),
            "RUNNER_TEMP": str(runner_temp),
        }
        result = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)],
            cwd=workspace,
            env=step_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        log.append(f"-- {step['name']}\n{result.stdout}")
        if "id" in step:
            outputs[step["id"]] = outputs_of(output_file)
        if result.returncode:
            log.append(f"-- {step['name']} failed with {result.returncode}")
            return finished(result.returncode)
    return finished(0)
