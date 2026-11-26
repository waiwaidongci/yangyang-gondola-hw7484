"""Apply a late supplement correction to an existing daily ledger.

Corrections only replace readings that were submitted as measured water. A
pending date is still unknown, so it cannot be corrected, and the calendar is
unchanged: a correction never adds, removes or moves a day.
"""

from .records import read_date, read_liters

EDITABLE = ("train", "holdout")


def apply_changes(rows: list[dict], changes: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return a corrected copy of ``rows`` plus the accepted per-day changes."""
    if not isinstance(changes, list) or not changes:
        raise ValueError("更正须至少包含一条日期与补水量。")
    by_date = {row["date"]: row for row in rows}
    updated = {row["date"]: dict(row) for row in rows}
    accepted = {}
    for line, change in enumerate(changes, start=1):
        if not isinstance(change, dict):
            raise ValueError(f"第 {line} 条更正格式有误。")
        unknown = set(change) - {"date", "liters", "note"}
        if unknown:
            raise ValueError(f"第 {line} 条更正包含未定义字段：{', '.join(sorted(unknown))}。")
        day = read_date(change.get("date"), line).isoformat()
        if day not in by_date:
            raise ValueError(f"第 {line} 条更正的日期 {day} 不在本台账内。")
        row = by_date[day]
        if row["split"] not in EDITABLE:
            raise ValueError(f"第 {line} 条更正指向待预测日期 {day}，该日实测尚未发生。")
        if "liters" not in change:
            raise ValueError(f"第 {line} 条更正缺少补水量。")
        liters = read_liters(change["liters"], row["split"], line)
        entry = {"date": day, "old_liters": row["liters"], "new_liters": liters}
        if day in accepted:
            entry["old_liters"] = accepted[day]["old_liters"]
        accepted[day] = entry
        updated[day]["liters"] = liters

    changes_out = []
    for day in sorted(accepted):
        entry = accepted[day]
        if entry["old_liters"] == entry["new_liters"]:
            continue
        note = next((c.get("note") for c in changes if isinstance(c, dict) and c.get("date") == day), None)
        changes_out.append({**entry, "note": note.strip() if isinstance(note, str) else ""})
    if not changes_out:
        raise ValueError("更正后的补水量与原记录相同，无需重算。")
    return [updated[row["date"]] for row in rows], changes_out
