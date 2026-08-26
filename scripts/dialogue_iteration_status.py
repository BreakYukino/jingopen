import json
import sys
from argparse import ArgumentParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from src.services.review.dialogue_iteration_registry import build_review_loop_status


def main() -> None:
    parser = ArgumentParser(description="Show manual dialogue-iteration status for archived sessions.")
    parser.add_argument("--user-id", default=None, help="Only include archives for this user.")
    parser.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format.",
    )
    args = parser.parse_args()

    result = build_review_loop_status(user_id=args.user_id)
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    _print_group("待对话迭代", result["pending_dialogue_iteration"])
    _print_group("已完成", result["completed"])
    if result["anomalies"]:
        _print_group("异常", result["anomalies"])


def _print_group(title: str, items: list[dict[str, object]]) -> None:
    print(f"\n{title}：{len(items)}")
    for item in items:
        print(
            "- "
            f"session={item.get('session_id')} "
            f"messages={item.get('message_count', '-')} "
            f"dialogue_iteration={item.get('dialogue_iteration', '-')} "
            f"affinity_events={item.get('affinity_events', '-')} "
            f"archive={item.get('archive_path', '-')}"
        )


if __name__ == "__main__":
    main()
