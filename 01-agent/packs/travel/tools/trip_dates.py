"""Travel pack tool: calendar arithmetic that needs no outside data."""

from datetime import date, timedelta

from strands import tool


@tool
def trip_dates(start_date: str, nights: int) -> dict:
    """Return the end date and the weekday of each day of a trip.

    Args:
        start_date: First day of the trip, as YYYY-MM-DD.
        nights: Number of nights, from 1 to 60.
    """
    try:
        start = date.fromisoformat(start_date)
    except ValueError:
        return {"error": "start_date must be YYYY-MM-DD"}
    if not 1 <= nights <= 60:
        return {"error": "nights must be between 1 and 60"}
    days = [start + timedelta(days=i) for i in range(nights + 1)]
    return {
        "start": days[0].isoformat(),
        "end": days[-1].isoformat(),
        "days": [{"date": d.isoformat(), "weekday": d.strftime("%A")} for d in days],
    }
