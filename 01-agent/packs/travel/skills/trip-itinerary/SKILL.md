---
name: trip-itinerary
description: Build a day-by-day trip itinerary in a fixed format. Use when the traveler asks for an itinerary, a plan for each day, or "what should I do each day".
---

# Trip itinerary

Produce an itinerary the traveler can follow without asking questions.

1. Collect what you need from the conversation: destination, start date, number of days,
   interests, daily budget. Ask once, briefly, only for what is missing.
2. Follow the template below exactly.
3. Fill each day with morning, afternoon and evening blocks. Keep travel time between blocks
   realistic and put one free block per two days.
4. End with the total estimated spend per day, using the `budget-check` skill when the
   traveler has given a budget.

## Template

```
TRIP: <destination>, <start date> to <end date> (<N> days)
TRAVELER: <name> | DAILY BUDGET: <amount and currency>

DAY 1 - <theme>
  Morning:   <place> (<minutes> min) - <why>
  Afternoon: <place> (<minutes> min) - <why>
  Evening:   <place> (<minutes> min) - <why>
  Est. spend: <amount>

...repeat for every day...

NOTES
  - Weather: <one line>
  - Transport: <one line>
```

Rules: one line per block, no more than 14 words; the theme names the area or idea of the day;
every amount carries its currency.
