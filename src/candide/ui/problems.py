def problems_text(rows) -> str:
    """One line per diagnostic: ``line:col severity message``."""
    lines = []
    for row in rows:
        line = row.get("line", row.get("start_line", 0))
        col = row.get("col", row.get("start_char", 0))
        severity = row.get("severity") or (row.get("data") or {}).get("severity", "")
        lines.append(f"{line}:{col} {severity} {row.get('message', '')}".rstrip())
    return "\n".join(lines)
