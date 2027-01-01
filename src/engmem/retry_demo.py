"""Search two synthetic decisions without touching the user's store or parse cache."""

from pathlib import Path
from tempfile import TemporaryDirectory

from engmem.cache import using_cache_root
from engmem.shell import shell_argument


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


def run() -> int:
    from engmem import cli

    with TemporaryDirectory(prefix="engmem-demo-") as directory:
        root = Path(directory)
        store = root / "store"
        sessions = store / "sessions"
        sessions.mkdir(parents=True)
        notes = {"order-attempts": ORIGINAL, "order-retries": CURRENT}
        for name, note in notes.items():
            (sessions / f"{name}.md").write_text(note, encoding="utf-8")

        with using_cache_root(root / "cache"):
            path = shell_argument(str(store))
            print(f'> engmem search "order request_id" --store {path}')
            print("The temporary store and cache are removed on exit. To repeat, run `engmem walkthrough retry`.")
            parser = cli.build_parser()
            search = parser.parse_args(["search", "order request_id", "--store", str(store)])
            result = cli.cmd_search(search, required_ids=frozenset(notes))
            if result:
                return result
            print(f"\n> engmem read order-retries --role decisions --store {path}")
            read = parser.parse_args(["read", "order-retries", "--role", "decisions", "--store", str(store)])
            return cli.cmd_read(read)
