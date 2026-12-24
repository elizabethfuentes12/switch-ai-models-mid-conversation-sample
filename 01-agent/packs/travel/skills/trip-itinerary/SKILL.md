---
name: trip-itinerary
description: Build a day-by-day trip itinerary in a fixed format. Use when the traveler asks for an itinerary, a plan for each day, or "what should I do each day".
---

# Trip itinerary

Produce an itinerary the traveler can follow without asking questions.

1. Collect what you need from the conversation: destination, start date, number of days,
   interests, daily budget. Ask once, briefly, only for what is missing.
2. Read `references/itinerary-template.md` with the `read` tool and follow its structure
   exactly.
3. Fill each day with morning, afternoon and evening blocks. Keep travel time between blocks
   realistic and put one free block per two days.
4. End with the total estimated spend per day, using the `budget-check` skill when the
   traveler has given a budget.
