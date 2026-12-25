"""Gift wall updater: record a delivered gift and rewrite the README gift wall.

Meant to run in a GitHub Actions job triggered by repository_dispatch:

    GIFT_ID=<from client_payload.gift> RUN_ID=<github.run_id> python -m app.wall

Inputs (environment variables, never interpolated into shell commands):
  GIFT_ID   gift chosen by the click handler; unknown ids are ignored
  RUN_ID    used to pick a gift repeatably if GIFT_ID is missing or unknown

Writes data/stats.json and the section of README.md between the GIFT-WALL markers.
The job is expected to commit and push those two files.
"""

import json
import os
from datetime import datetime, timezone

from app.gifts import ROOT, gifts_by_id, load_config, resolve_gift

STATS_PATH = ROOT / "data" / "stats.json"
README_PATH = ROOT / "README.md"

WALL_START = "<!-- GIFT-WALL:START -->"
WALL_END = "<!-- GIFT-WALL:END -->"


def load_stats(path=STATS_PATH):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"total": 0, "by_gift": {}, "recent": []}


def record(stats, gift, wall_size, now=None):
    now = now or datetime.now(timezone.utc)
    stats["total"] += 1
    stats["by_gift"][gift["id"]] = stats["by_gift"].get(gift["id"], 0) + 1
    entry = {
        "visitor": stats["total"],
        "gift": gift["id"],
        "time": now.strftime("%Y-%m-%d %H:%M UTC"),
    }
    stats["recent"] = ([entry] + stats["recent"])[:wall_size]
    return stats


def render_wall(stats, catalogue):
    lines = [WALL_START, "", f"**{stats['total']} gifts delivered so far.** Latest deliveries:", ""]
    if not stats["recent"]:
        lines.append("_Nobody yet. Be the first!_")
    else:
        lines.append("| Visitor | Gift | When |")
        lines.append("| --- | --- | --- |")
        for e in stats["recent"]:
            gift = catalogue.get(e["gift"], {"name": e["gift"], "image": ""})
            icon = f'<img src="{gift["image"]}" width="24" alt="">'
            lines.append(f'| #{e["visitor"]} | {icon} {gift["name"]} | {e["time"]} |')
    lines += ["", WALL_END]
    return "\n".join(lines)


def replace_wall(readme_text, wall):
    start = readme_text.index(WALL_START)
    end = readme_text.index(WALL_END) + len(WALL_END)
    return readme_text[:start] + wall + readme_text[end:]


def main():
    config = load_config()
    gift = resolve_gift(config, os.environ.get("GIFT_ID", ""), os.environ.get("RUN_ID", "0"))
    stats = record(load_stats(), gift, config["wall_size"])

    STATS_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATS_PATH.write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")

    readme = README_PATH.read_text(encoding="utf-8")
    README_PATH.write_text(replace_wall(readme, render_wall(stats, gifts_by_id(config))), encoding="utf-8")

    print(f"Delivered {gift['id']} to visitor #{stats['total']}")


if __name__ == "__main__":
    main()
