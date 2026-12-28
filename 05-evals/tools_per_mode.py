"""Experiment: does each mode reach for the capability it has?

Toolbox and SDK have the pack's ``check_python_syntax`` tool, so a syntax question should call it. Builder has
the pack's skills instead, so a code review should load one through the harness ``skills`` tool. ``ToolCalled``
reads the list of tools the model called, with no LLM judge.

    01-agent/.venv/bin/python 05-evals/tools_per_mode.py [--models openai/gpt-6-luna,anthropic/claude-haiku-5-5]
"""

import argparse

from agent_turns import conversation
from strands_evals import Case, Experiment
from strands_evals.evaluators import ToolCalled

BROKEN = "def avg(xs):\n    return sum(xs) / len(xs"
PROMPTS = {
    "toolbox": f"Use your tool to check whether this Python is valid, then answer in one sentence:\n\n{BROKEN}",
    "sdk": f"Use your tool to check whether this Python is valid, then answer in one sentence:\n\n{BROKEN}",
    "builder": f"Review this Python code following your code-review skill, in three bullets:\n\n{BROKEN}",
}
EXPECTED_TOOL = {"toolbox": "check_python_syntax", "sdk": "check_python_syntax", "builder": "skills"}


def task(case: Case) -> dict:
    answer, tools = conversation(case.metadata["mode"], [(case.metadata["model"], case.input)])
    return {"output": answer, "trajectory": tools}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", default="openai/gpt-6-luna,anthropic/claude-haiku-5-5")
    args = parser.parse_args()
    for mode, tool in EXPECTED_TOOL.items():
        cases = [
            Case(name=f"{mode}: {model}", input=PROMPTS[mode], metadata={"mode": mode, "model": model})
            for model in args.models.split(",")
        ]
        report = Experiment(cases=cases, evaluators=[ToolCalled(tool_name=tool)]).run_evaluations(task)
        for case, passed, reason in zip(cases, report.test_passes, report.reasons, strict=False):
            print(f"{'PASS' if passed else 'FAIL'}  {case.name}  ({reason})")


if __name__ == "__main__":
    main()
