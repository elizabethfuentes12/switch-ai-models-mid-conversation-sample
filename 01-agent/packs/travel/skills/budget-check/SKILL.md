---
name: budget-check
description: Check whether a trip fits a budget and split the money per day. Use when the traveler gives a total budget or asks how much they can spend per day, or whether something is affordable.
---

# Budget check

1. Gather: total budget, currency, number of nights, flight cost, lodging cost per night.
   Prices come from the traveler or from tools when you have them; never from memory.
2. Before computing anything, read `references/budget-rules.md` (path under the skill's
   Location) with the `read` tool. The category percentages come from that file only; do not
   use your own split.
3. Compute every number with `programmatic_tool_caller` (print the results). Do not do
   arithmetic in your head.
4. Answer with: fixed costs (flights, lodging), money left, money per day, and the split by
   category. If the money left is negative, say by how much and propose one concrete change.
