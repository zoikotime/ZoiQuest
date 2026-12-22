"""The coverage object a crawl response carries, for a crawl recorded under the current definition."""


def recorded_coverage(state: str | None, reason: str | None) -> dict:
    if state is None:
        return {"state": None, "reason": reason, "basis": None, "recorded": None, "reviewedAt": None}
    return {
        "state": state,
        "reason": reason,
        "basis": "recorded",
        "recorded": {"state": state, "reason": reason},
        "reviewedAt": None,
    }
