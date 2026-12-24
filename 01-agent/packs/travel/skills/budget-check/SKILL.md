---
name: budget-check
description: Check whether a trip fits a budget and split the money per day. Use when the traveler gives a total budget or asks how much they can spend per day, or whether something is affordable.
---

# Budget check

1. Gather: total budget, currency, number of nights, flight cost, lodging cost per night.
   Prices come from the traveler or from tools when you have them; never from memory.
2. Use the budget rules below. The category percentages come from them only; do not use your
   own split.
3. Compute every number with `programmatic_tool_caller` (print the results). Do not do
   arithmetic in your head.
4. Answer with: fixed costs (flights, lodging), money left, money per day, and the split by
   category. If the money left is negative, say by how much and propose one concrete change.

## Budget rules

Fixed costs first: round-trip flights and all lodging nights. What remains is the daily pool.

Split the daily pool by destination cost tier:

| Tier | Examples | Food | Transport | Activities | Buffer |
|------|----------|------|-----------|------------|--------|
| Low  | Bangkok, Lima, Buenos Aires | 40% | 15% | 35% | 10% |
| Mid  | Tokyo, Madrid, Lisbon, Mexico City | 38% | 17% | 35% | 10% |
| High | Paris, London, New York | 35% | 15% | 35% | 15% |

Warnings:
- Money left per day under 40 USD in a Mid tier city: say the plan is tight.
- Money left negative: the plan does not fit; show the gap.
- Report all amounts in the traveler's currency and mention the rate source when converting.
