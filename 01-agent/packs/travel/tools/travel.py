"""Travel tools: deterministic stand-ins for real flight, hotel, weather and FX services.

They exist so the sample runs offline and gives the same answer twice, which makes the
model-switch comparison fair. To use real services, replace the bodies and keep the
signatures and docstrings: the model reads the docstrings, not the code.
"""

from __future__ import annotations

import hashlib

from strands import tool

# Rough one-way economy price bands (USD) by route length class.
_REGION = {
    "new york": "NA",
    "san francisco": "NA",
    "seattle": "NA",
    "mexico city": "NA",
    "london": "EU",
    "paris": "EU",
    "madrid": "EU",
    "rome": "EU",
    "lisbon": "EU",
    "tokyo": "AS",
    "seoul": "AS",
    "bangkok": "AS",
    "singapore": "AS",
    "buenos aires": "SA",
    "bogota": "SA",
    "santiago": "SA",
    "lima": "SA",
}
_BAND = {
    ("NA", "NA"): (180, 380),
    ("NA", "EU"): (420, 780),
    ("NA", "AS"): (650, 1250),
    ("NA", "SA"): (380, 760),
    ("EU", "AS"): (520, 980),
    ("EU", "SA"): (560, 980),
}
_AIRLINES = ["Aurora Air", "Meridian", "Skyline", "Condor Pacific", "Nimbus"]

# (low C, high C, rain days per month) by city and month number.
_CLIMATE = {
    "tokyo": {3: (6, 15, 10), 4: (11, 20, 11), 7: (22, 31, 11), 10: (14, 23, 11), 12: (3, 12, 4)},
    "paris": {3: (4, 12, 10), 6: (13, 24, 9), 9: (11, 21, 8), 12: (2, 7, 11)},
    "bangkok": {1: (23, 33, 1), 6: (26, 33, 18), 12: (22, 32, 1)},
    "lima": {1: (20, 28, 0), 7: (15, 19, 0), 12: (18, 25, 0)},
    "lisbon": {6: (17, 27, 2), 12: (9, 15, 11)},
    "madrid": {6: (15, 29, 4), 12: (2, 10, 6)},
    "london": {6: (12, 21, 9), 12: (3, 8, 12)},
    "rome": {6: (16, 29, 5), 12: (5, 13, 9)},
    "new york": {6: (18, 27, 11), 12: (0, 6, 11)},
}
_NIGHTLY = {
    "tokyo": 140,
    "paris": 170,
    "london": 190,
    "new york": 220,
    "bangkok": 70,
    "lima": 65,
    "madrid": 110,
    "rome": 130,
    "lisbon": 105,
    "buenos aires": 75,
}

# USD per 1 unit of currency.
_USD_PER = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "JPY": 0.0067,
    "THB": 0.028,
    "PEN": 0.27,
    "ARS": 0.001,
    "MXN": 0.054,
    "COP": 0.00025,
    "CLP": 0.0011,
    "KRW": 0.00072,
}


def _seed(*parts: str) -> int:
    return int(hashlib.sha256("|".join(p.lower() for p in parts).encode()).hexdigest(), 16)


@tool
def search_flights(
    origin: str, destination: str, depart_date: str, max_price_usd: float | None = None
) -> list[dict]:
    """Search one-way economy flights between two cities.

    Args:
        origin: Departure city, for example "San Francisco".
        destination: Arrival city, for example "Tokyo".
        depart_date: Departure date as YYYY-MM-DD.
        max_price_usd: Optional price ceiling in USD; more expensive options are dropped.
    """
    a, b = _REGION.get(origin.lower(), "NA"), _REGION.get(destination.lower(), "EU")
    low, high = _BAND.get((a, b)) or _BAND.get((b, a)) or (300, 900)
    seed = _seed(origin, destination, depart_date)
    options = []
    for i in range(3):
        price = low + (seed >> (8 * i)) % (high - low)
        options.append(
            {
                "airline": _AIRLINES[(seed >> (4 * i)) % len(_AIRLINES)],
                "route": f"{origin} -> {destination}",
                "date": depart_date,
                "depart_hour": 6 + (seed >> (3 * i)) % 15,
                "stops": (seed >> i) % 2,
                "price_usd": float(price),
            }
        )
    options = sorted(options, key=lambda o: o["price_usd"])
    if max_price_usd is not None:
        options = [o for o in options if o["price_usd"] <= max_price_usd]
    return options


@tool
def search_hotels(city: str, nights: int, max_price_per_night_usd: float | None = None) -> list[dict]:
    """Search hotels in a city for a number of nights.

    Args:
        city: City name.
        nights: Number of nights.
        max_price_per_night_usd: Optional nightly price ceiling in USD.
    """
    base = _NIGHTLY.get(city.lower(), 120)
    seed = _seed(city, str(nights))
    tiers = [("Budget stay", 0.55), ("Central comfort", 1.0), ("Boutique", 1.45)]
    rows = [
        {
            "name": f"{name} {city.title()}",
            "price_per_night_usd": round(base * f + seed % 9, 2),
            "total_usd": round((base * f + seed % 9) * nights, 2),
            "nights": nights,
        }
        for name, f in tiers
    ]
    if max_price_per_night_usd is not None:
        rows = [r for r in rows if r["price_per_night_usd"] <= max_price_per_night_usd]
    return rows


@tool
def get_weather(city: str, month: int) -> dict:
    """Typical weather for a city in a given month (climate normals, not a forecast).

    Args:
        city: City name.
        month: Month number, 1 to 12.
    """
    table = _CLIMATE.get(city.lower(), {})
    if month in table:
        low, high, rain = table[month]
        return {
            "city": city,
            "month": month,
            "low_c": low,
            "high_c": high,
            "rain_days": rain,
            "source": "climate normals",
        }
    near = min(table, key=lambda m: abs(m - month)) if table else None
    if near is None:
        return {"city": city, "month": month, "error": "no climate data for this city"}
    low, high, rain = table[near]
    return {
        "city": city,
        "month": month,
        "low_c": low,
        "high_c": high,
        "rain_days": rain,
        "source": f"estimate from month {near}",
    }


@tool
def convert_currency(amount: float, from_currency: str, to_currency: str) -> dict:
    """Convert an amount between currencies using fixed reference rates.

    Args:
        amount: Amount to convert.
        from_currency: ISO code, for example "USD".
        to_currency: ISO code, for example "JPY".
    """
    f, t = from_currency.upper(), to_currency.upper()
    if f not in _USD_PER or t not in _USD_PER:
        return {"error": f"unsupported currency; supported: {sorted(_USD_PER)}"}
    value = amount * _USD_PER[f] / _USD_PER[t]
    return {
        "amount": amount,
        "from": f,
        "to": t,
        "result": round(value, 2),
        "rate": round(_USD_PER[f] / _USD_PER[t], 6),
        "source": "fixed reference rates",
    }
