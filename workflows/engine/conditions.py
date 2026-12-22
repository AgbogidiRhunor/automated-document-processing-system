"""Condition evaluators. Each returns (matched: bool, explanation: str)."""
from datetime import date
from decimal import Decimal, InvalidOperation

from extraction.services.normalize import parse_date


def _field(ctx, name):
    return ctx.extracted_data.get(name)


def category_equals(ctx, cfg):
    wanted = cfg.get("category")
    actual = ctx.document.category_id
    name = ctx.document.category.name if ctx.document.category else "none"
    return actual == wanted, f"category is {name}"


def field_matches(ctx, cfg):
    value = _field(ctx, cfg["field"])
    if isinstance(value, list):
        value = ", ".join(map(str, value))
    actual = ("" if value is None else str(value)).strip().lower()
    expected = str(cfg["value"]).strip().lower()
    op = cfg.get("operator", "equals")
    result = {
        "equals": actual == expected,
        "not_equals": actual != expected,
        "contains": expected in actual,
        "starts_with": actual.startswith(expected),
    }.get(op, False)
    return result, f"{cfg['field']} is “{actual or 'empty'}”"


def status_equals(ctx, cfg):
    return ctx.document.status == cfg["status"], f"status is {ctx.document.status}"


def _amount(ctx, cfg):
    raw = _field(ctx, cfg["field"])
    try:
        return Decimal(str(raw)) if raw not in (None, "") else None
    except InvalidOperation:
        return None


def amount_gt(ctx, cfg):
    amount = _amount(ctx, cfg)
    if amount is None:
        return False, f"{cfg['field']} is not available"
    return amount > Decimal(str(cfg["value"])), f"{cfg['field']} is {amount}"


def amount_lt(ctx, cfg):
    amount = _amount(ctx, cfg)
    if amount is None:
        return False, f"{cfg['field']} is not available"
    return amount < Decimal(str(cfg["value"])), f"{cfg['field']} is {amount}"


def date_in_range(ctx, cfg):
    name = cfg.get("field")
    if name:
        when = parse_date(_field(ctx, name))
    else:
        when = ctx.document.uploaded_at.date()
    if when is None:
        return False, f"{name or 'date'} is not available"
    start = date.fromisoformat(cfg["start"]) if cfg.get("start") else None
    end = date.fromisoformat(cfg["end"]) if cfg.get("end") else None
    ok = (start is None or when >= start) and (end is None or when <= end)
    return ok, f"date is {when.isoformat()}"


REGISTRY = {
    "category_equals": category_equals,
    "field_matches": field_matches,
    "status_equals": status_equals,
    "amount_gt": amount_gt,
    "amount_lt": amount_lt,
    "date_in_range": date_in_range,
}


def evaluate(conditions, ctx):
    """All conditions must match. Returns (matched, results list)."""
    results, matched = [], True
    for condition in conditions:
        func = REGISTRY.get(condition["type"])
        if func is None:
            results.append({"type": condition["type"], "matched": False, "detail": "unknown condition"})
            matched = False
            continue
        try:
            ok, detail = func(ctx, condition["config"])
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"error: {exc}"
        results.append({"type": condition["type"], "matched": bool(ok), "detail": detail})
        matched = matched and bool(ok)
    return matched, results
