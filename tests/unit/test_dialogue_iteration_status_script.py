import json
import subprocess
import sys


def test_dialogue_iteration_status_text_output() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/dialogue_iteration_status.py", "--user-id", "missing_user"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )

    assert "待AI复盘" not in result.stdout
    assert "待对话迭代" in result.stdout
    assert "已完成" in result.stdout


def test_dialogue_iteration_status_json_output() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "scripts/dialogue_iteration_status.py",
            "--user-id",
            "missing_user",
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )

    data = json.loads(result.stdout)
    assert set(data) == {
        "all",
        "pending_dialogue_iteration",
        "completed",
        "anomalies",
    }
