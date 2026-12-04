---
id: cb65b527-e1a0-4717-ad71-0791a24870eb
title: "Measurements"
aliases: ["Calibration Log"]
tags:
  - topic
  - "measurement"
---

# Measurements

The calibration log links back to [[Atlas|the atlas]] and explains the units.

## Calibration

| Sensor | Unit | Reading | Notes |
|---|---|---|---|
| Barometer | kPa | 101.3 | sea level |
| Ruler | m | 2.50 | escaped pipe in `a \| b` |
| Thermometer | °C | 21.5 | Unicode degree sign |

> [!warning] Calibration context
> These are synthetic values for tests, never real measurements.

The relation is described by $R = V / I$ and the block:

$$
R = \frac{V}{I}
$$

```mermaid
flowchart LR
  Sensor --> Reading
  Reading --> Note
```

Citation context: "Calibration is recorded before use" [@roe2023, §2].

See also [[Broken Target]] and the anchor [[Atlas#^atlas-anchor]].
