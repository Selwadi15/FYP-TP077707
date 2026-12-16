"""Which earlier scans a newly approved contact gets alerts for. Rows in, scan ids out. The rule is the alert rule
applied to existing scans: confirmed, threatened, alerted, not a duplicate, inside the window, not yet alerted to this
contact."""


def eligible(rows, hours, statuses):
    """Scan ids that get an alert row, oldest first as given. rows come from AdminDatabase.backfill_candidates.
    hours <= 0 turns the backfill off. A scan exactly `hours` old still counts."""
    if hours <= 0:
        return []
    return [r["scan_id"] for r in rows
            if 0 <= r["age_hours"] <= hours
            and r["status"] == "confirmed"
            and r["iucn_status"] in statuses
            and r["alerted"]
            and r["duplicate_of"] is None
            and not r["already"]
            and r["in_region"]]
