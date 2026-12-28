"""Experiment: does the second model answer from what the first model was told?

One case per mode and pair of models. Turn 1 goes to the first model and gives it a codeword. Turn 2 goes to
the second model in the same conversation and asks for it. ``Contains`` scores the answer, with no LLM judge.

    01-agent/.venv/bin/python 05-evals/context_after_switch.py [--models openai/gpt-6-luna,anthropic/claude-haiku-5-5]
"""

import argparse
import itertools

from agent_turns import conversation
from strands_evals import Case, Experiment
from strands_evals.evaluators import Contains

CODEWORD = "MANGO-17"
MODES = ("toolbox", "builder", "sdk")


def task(case: Case) -> dict:
    first, second = case.metadata["models"]
    answer, _ = conversation(
        case.metadata["mode"],
        [
            (first, f"Remember this codeword for later: {CODEWORD}. Reply only OK."),
            (second, "What codeword did I give you earlier? Reply with the codeword only."),
        ],
    )
    return {"output": answer}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", default="openai/gpt-6-luna,anthropic/claude-haiku-5-5")
    parser.add_argument("--modes", default=",".join(MODES))
    args = parser.parse_args()
    models = args.models.split(",")
    cases = [
        Case(
            name=f"{mode}: {a} then {b}",
            input=f"codeword told to {a}, asked of {b}",
            metadata={"mode": mode, "models": [a, b]},
        )
        for mode in args.modes.split(",")
        for a, b in itertools.permutations(models, 2)
    ]
    report = Experiment(cases=cases, evaluators=[Contains(value=CODEWORD)]).run_evaluations(task)
    for case, passed, reason in zip(cases, report.test_passes, report.reasons, strict=False):
        print(f"{'PASS' if passed else 'FAIL'}  {case.name}  ({reason})")
    print(f"overall score: {report.overall_score:.2f}")


if __name__ == "__main__":
    main()
