"""Make thumbnails for listing photos uploaded before thumbnails existed.

Run once after deploying: `docker compose exec -T api python -m app.thumbnails`.
Safe to run again; it only touches photos that have no thumbnail yet.
"""

from __future__ import annotations

import app.models  # noqa: F401  (registers every table)
from app.core.db import new_session
from app.modules.catalog.service import backfill_thumbnails


def main() -> None:
    with new_session() as db:
        made = backfill_thumbnails(db)
    print(f"Made {made} thumbnails.")


if __name__ == "__main__":
    main()
