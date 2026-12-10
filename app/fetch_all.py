"""CLI entry point to trigger a full LeetCode fetch run: python -m app.fetch_all"""

import asyncio
import json
import logging

from app.database import init_db
from app.fetcher import run_fetch_all


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    init_db()
    summary = asyncio.run(run_fetch_all(trigger="cli"))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
