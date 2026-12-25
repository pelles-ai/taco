"""Run shared_job.py the way its docstring says: approved, and turned down."""

from __future__ import annotations

import subprocess
import sys

from conftest import EXAMPLES_DIR


def run(*args: str, answers: str = "") -> str:
    done = subprocess.run(
        [sys.executable, "shared_job.py", *args],
        cwd=EXAMPLES_DIR,
        input=answers,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_everybody_signs():
    out = run("--yes")
    assert "settled after 3 rounds" in out
    assert out.count("approved by Priya Nair") == 2
    assert out.count("Total: $174,200") == 2  # the rounds, then the firm prices


def test_one_says_no():
    out = run(answers="y\nn\n")
    assert out.count("approved by Priya Nair") == 1
    assert "No total: somebody is missing." in out.split("firm prices")[1]
