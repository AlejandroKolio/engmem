"""Search two synthetic decisions without touching the user's store or parse cache."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

from engmem.cli import main as engmem


ORIGINAL = """\
---
id: order-attempts
title: Order request IDs
date: 2026-01-08
status: superseded
superseded_by: order-retries
entities: [request_id, OrderBook]
---

## Decision Log

Generate a new request_id on each attempt to trace individual requests.
"""

CURRENT = """\
---
id: order-retries
title: Retrying an order after a timeout
date: 2026-01-15
status: active
entities: [request_id, OrderBook]
---

## Decision Log

Reuse one request_id per order, including retries.
If the service accepts the order but the reply is lost, a new ID places a second order.
Source: demo_orders/orders.py, OrderBook.place_order
"""


def demo() -> int:
    with TemporaryDirectory(prefix="engmem-demo-") as directory:
        root = Path(directory)
        os.environ["XDG_CACHE_HOME"] = str(root / "cache")
        store = root / "store"
        sessions = store / "sessions"
        sessions.mkdir(parents=True)
        for name, note in (("order-attempts", ORIGINAL), ("order-retries", CURRENT)):
            (sessions / f"{name}.md").write_text(note, encoding="utf-8")

        print('> engmem search "order request_id"')
        result = engmem(["search", "order request_id", "--store", str(store)])
        if result:
            return result
        print("\n> engmem read order-retries --role decisions")
        return engmem(["read", "order-retries", "--role", "decisions", "--store", str(store)])


if __name__ == "__main__":
    raise SystemExit(demo())
