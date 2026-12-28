# How HECS measures the battery

HECS learns while the house runs normally. It never requests a charge or a discharge to collect evidence. The configured capacity and efficiency remain the planning values until both measurements pass the checks below. Reserve, maximum power and your permissions still apply after calibration.

## Meter requirements

Use simultaneous battery charge and discharge power in kW at the same AC measurement point and state of charge in percent. The state of charge should describe the same battery bank. A DC cell meter, a mixed AC/DC pair or a state of charge that already excludes the configured reserve changes what these calculations mean. Repeated observations alone cannot detect a consistently wrong scale. Compare the readings with the inverter's own energy registers, especially after replacing equipment.

A run starts above 0.3 kW. HECS integrates power between readings using their average and the actual elapsed seconds. It stops at the last reading in the same direction before power falls below 0.05 kW or reverses. It discards interrupted runs when a reading is missing, both directions exceed 0.05 kW, time runs backwards, a gap exceeds three minutes, or charge level jumps implausibly or moves the wrong way by more than two points. Restarting discards unfinished runs.

## Why both directions matter

Suppose one discharge delivers 4.86 kWh as charge falls by 60 percentage points. That implies 8.10 kWh of AC output across a full charge range. A corresponding charge that takes 6.00 kWh for a 60-point rise implies 10.00 kWh of AC input across that range. HECS compares independent runs after scaling each to 100 percentage points.

| Quantity | Calculation | Example |
|---|---|---:|
| Median input per full range, I | charge energy × 100 / rise in points | 10.00 kWh |
| Median output per full range, O | discharge energy × 100 / fall in points | 8.10 kWh |
| Round-trip efficiency | O / I | 81% |
| Stored capacity with equal one-way efficiency | square root of I × O | 9.00 kWh |
| AC energy available from full to 10% reserve | 9.00 × 0.90 × 0.90 | 7.29 kWh |

Using the 8.10 kWh output as stored capacity and applying another discharge loss would count the loss twice. An unpaired discharge estimate is useful for diagnosis only. Full-range capacity and the amount available above the reserve are different quantities.

## When the planner can use the measurements

HECS retains at most 60 completed runs spanning at least 20 percentage points. Calibration uses runs spanning at least 40 points from the last 60 days of readings. Very small changes can exaggerate a one-point rounding error.

- **Evidence.** Each direction needs seven accepted runs, including three spanning at least 55 points. Each direction must cover at least five distinct UTC dates. The displayed day count is the smaller of the two date counts.
- **Diversity.** In each direction the spans must vary by at least ten points or the maximum average power must be at least 1.25 times the minimum. This checks repeated observations under different conditions.
- **Consistency.** HECS removes implausible readings and isolated values more than 10% from the directional median. At least 80% of eligible runs in each direction must survive. The spread is the largest retained percentage deviation from either original median. It must be at most 6%.
- **Physical checks.** The paired estimate must imply 60% to 100% round-trip efficiency and 40% to 120% of the configured capacity. A disagreement, stale history or insufficient evidence keeps or restores the configured planning values.

Low, medium and high confidence describe the evidence checks. They are not statistical probabilities. Medium requires at least three consistent observations each way. Only high confidence changes the planner. Rejections include interrupted open runs and current exclusions. A legacy list of discharge readings can inform the display, but lacks the evidence to change planning.

The separate long-window efficiency check balances charged and discharged energy with the difference in stored energy across observed intervals. It needs enough throughput and cannot fill missing hours. It can disagree with the paired estimate when losses depend on power or temperature, when standby draw is significant or when readings use different meter boundaries.

## Battery wear and cost

Set wear in the same currency as the tariff per kWh delivered from the battery. For example, a wear allowance of 0.03 and 4 kWh of AC output add 0.12 to the economic plan cost. This includes battery output to the house or grid. Charging energy, solar sent directly to the house and exported solar incur no additional wear allowance. The default zero value leaves economics unchanged.

- `Plan.energy_cost` is grid purchases less export credits.
- `Plan.wear_cost` is `Plan.discharged_kwh` multiplied by the configured wear allowance.
- `Plan.cost` already includes both amounts. Use the energy component for a tariff-only comparison. Never add wear to the total again.

The planner also accounts for round-trip losses through the battery energy balance. Do not include those electricity losses a second time in the wear allowance. If wear is uncertain, compare results at zero and a plausible nonzero value before relying on a small projected saving.

## Comparing measured days

The historical replay uses the actual energy bill as its reference. The planned figure includes the inventory adjustment and only the **difference** in wear between simulated and measured battery output. If each discharged 8 kWh, the wear adjustment is zero. If HECS discharged 2 kWh more at 0.03 per kWh, the adjustment adds 0.06. The replay knows future demand and solar production, so it describes a best case.

The daily watch-only comparison remains energy-only. It uses the capacity and efficiency from the start of the day for that day's energy balance and closing credit. Charge rates and live power limits can still change during the day. The next day adopts the latest calibration. Existing completed comparisons are retained. An unsettled day from an older version without its calibration cannot be settled reliably after restart and is excluded.
