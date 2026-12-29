"""Reproducible evaluation runner for agmemo (offline deterministic + optional live LLM)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

from agmemo.guard import check_note_transition

REPO_ROOT = Path(__file__).resolve().parent.parent
DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
SKILL_PATH = REPO_ROOT / "skills" / "agmemo" / "SKILL.md"


def run_offline_guard_eval() -> dict[str, Any]:
    """Run deterministic guard transition fixtures with zero API calls."""
    dataset_path = DATASETS_DIR / "guard_adversarial.jsonl"
    cases = [json.loads(line) for line in dataset_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    passed = 0
    details: list[dict[str, Any]] = []
    for case in cases:
        violations = check_note_transition(f"{case['id']}.md", case["before"], case["after"])
        got_ok = len(violations) == 0
        got_codes = sorted(v.code for v in violations)
        expected_codes = sorted(case["expected_codes"])
        ok = (got_ok == case["expect_ok"]) and (got_codes == expected_codes)
        if ok:
            passed += 1
        details.append(
            {
                "id": case["id"],
                "name": case["name"],
                "passed": ok,
                "expected_ok": case["expect_ok"],
                "got_ok": got_ok,
                "expected_codes": expected_codes,
                "got_codes": got_codes,
            }
        )

    return {
        "track": "offline_guard_adversarial",
        "total": len(cases),
        "passed": passed,
        "accuracy": round(passed / len(cases), 4) if cases else 0.0,
        "details": details,
    }


def _chat_completion(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps(
        {
            "model": model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
    ).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
        payload = json.loads(resp.read().decode("utf-8"))
    return str(payload["choices"][0]["message"]["content"])


def _extract_choice(reply: str) -> str | None:
    match = re.search(r"\b([ABCD])\b", reply.strip().upper())
    return match.group(1) if match else None


def run_live_precedence_eval(
    *,
    model: str,
    base_url: str,
    api_key: str,
) -> dict[str, Any]:
    """Compare baseline vs. agmemo skill on closed-pool precedence & supersession cases."""
    dataset_path = DATASETS_DIR / "precedence.jsonl"
    cases = [json.loads(line) for line in dataset_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    skill_text = SKILL_PATH.read_text(encoding="utf-8")

    arms = {
        "baseline": (
            "You are a helpful assistant answering questions from a Markdown note. "
            "Reply with ONLY the single letter (A, B, C, or D)."
        ),
        "agmemo_skill": (
            skill_text + "\n\nWhen answering the user's multiple-choice question below, follow the agmemo "
            "precedence rules strictly and reply with ONLY the single letter (A, B, C, or D)."
        ),
    }

    arm_results: dict[str, Any] = {}
    for arm_name, sys_prompt in arms.items():
        correct = 0
        details: list[dict[str, Any]] = []
        for case in cases:
            choices_str = "\n".join(f"{k}) {v}" for k, v in case["choices"].items())
            user_prompt = (
                f"Note:\n\n{case['note']}\n\nQuestion: {case['question']}\n\n{choices_str}\n\nAnswer (single letter):"
            )
            reply = _chat_completion(
                base_url=base_url,
                api_key=api_key,
                model=model,
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
            )
            picked = _extract_choice(reply)
            ok = picked == case["expected"]
            if ok:
                correct += 1
            details.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "expected": case["expected"],
                    "picked": picked,
                    "passed": ok,
                }
            )
        arm_results[arm_name] = {
            "total": len(cases),
            "correct": correct,
            "accuracy": round(correct / len(cases), 4) if cases else 0.0,
            "details": details,
        }

    return {"track": "live_precedence", "model": model, "arms": arm_results}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run agmemo evaluation tracks.")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--model", default="gpt-4o-mini")
    parser.add_argument("--base-url", default="https://api.openai.com/v1")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    if args.mode == "offline":
        report = run_offline_guard_eval()
    else:
        api_key = os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            sys.exit("OPENAI_API_KEY is required for --mode live")
        report = run_live_precedence_eval(model=args.model, base_url=args.base_url, api_key=api_key)

    rendered = json.dumps(report, indent=2)
    print(rendered)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")

    if args.mode == "offline" and report["passed"] != report["total"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
