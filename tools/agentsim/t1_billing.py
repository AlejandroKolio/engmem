"""Cross-check resume increments against the frozen token prices without repricing a session."""

from decimal import Decimal

from agentsim import live, t1_records


def _price(call):
    prices = live.PRICES.get(call.model)
    if not prices:
        return None
    counts = [call.usage.get(name, 0) for name in (
        "input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
    )]
    if not all(type(value) is int and value >= 0 for value in counts) or not any(counts):
        return None
    return Decimal(str(live.usd(call.usage, prices)))


def audit(logs: list[t1_records.ChainLog]) -> dict[str, int]:
    low, high = map(Decimal, live.COST_AGREEMENT)
    calls = resumes = missing = unchecked = suspect = 0
    for log in logs:
        for session in log.sessions:
            previous = None
            for index, call in enumerate(session.calls):
                calls += 1
                raw = call.usage.get("total_cost_usd")
                total = Decimal(str(raw)) if t1_records._amount(raw) else None
                price = _price(call)
                missing += price is None
                if index:
                    resumes += 1
                    if previous is None or total is None or price is None:
                        unchecked += 1
                    elif not low * price <= total - previous <= high * price:
                        suspect += 1
                previous = total
    return dict(calls=calls, resumes=resumes, missing_usage=missing,
                unchecked_resumes=unchecked, suspect_resumes=suspect)
