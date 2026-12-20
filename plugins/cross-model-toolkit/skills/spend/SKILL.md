---
name: spend
description: >-
  Show what the second model (PAL / OpenRouter) has really cost: USD charged, tokens and time per
  model, from the guard's log. TRIGGER when the user runs `/spend` or asks how much the second
  model, the debates or OpenRouter have cost or how long they took. DO NOT TRIGGER for the cost of
  Claude itself or for choosing a model by price.
metadata:
  type: meta
  author: Sergio + Claude
  version: "1.0.0"
---

# Spend — what the second model has really cost

Run, adding `--days N` if the user asked about a period:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/pal_spend.py" --state "${CLAUDE_PLUGIN_DATA}" --state "${CLAUDE_PLUGIN_ROOT}/state"
```

The first folder is this plugin's log; the second only exists where a project launches the guard
straight from a checkout of the toolkit. A missing folder is not an error. It reads local files and
sends nothing.

Give the total and the per-model figures as printed. These are the amounts OpenRouter reported
charging, not estimates. The `no cost` column counts sends whose cost was never recorded: say how many
there are, because their cost is unknown, not zero.
