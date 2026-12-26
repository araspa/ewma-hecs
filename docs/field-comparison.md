# How to compare HECS with the house

Keep your current controller in charge and set HECS to Watch only. The **Five-minute
comparison** starts collecting once the meters and the battery plan are available.
Open **Metered vs modelled** on a newly generated Energy page. Keep a copy of any
hand-edited dashboard before regenerating it. Missing results appear as unknown.

## What the number means

The sensor is the difference between two costs over the same observed minutes.
A positive amount means HECS would have cost less in this simulation. A negative
amount means the existing operation cost less. It is possible to import fewer
kWh and spend more. Neither the state nor its attributes show verified bill savings.

| Quantity | Meaning |
| --- | --- |
| Measured | Import less paid export from observed power, integrated at the sampled tariffs |
| Raw model | Import less paid export with a virtual battery following the previously recorded HECS decisions |
| Stock credit | Extra stored energy left by the model, valued at a replacement price. A deficit gives a negative credit |
| Wear difference | Extra AC discharge by the model times the configured cycling cost per kWh. Zero when the configured rate is zero |
| Modelled | Raw model minus stock credit plus wear difference |
| Five-minute comparison | Measured minus modelled |

For example, suppose measured purchases cost $3.00 and simulated purchases cost
$2.70, with no sales. The model finishes with $0.40 less stored energy and adds
$0.05 of wear. Its adjusted cost is $3.15 and the sensor shows −$0.15. Treat this
as an extra cost. The sign changes if the inventory difference changes sufficiently.

## How an interval qualifies

- HECS uses a decision **after** it is made. When the next sample arrives, the last
  measured power and chosen action cover the time between samples. Times are split
  at five-minute clock boundaries. A changed price at a boundary applies on the new
  side. Price changes inside a bucket follow the observation cadence. The battery
  level is interpolated to the boundary.
- The simulation starts from observed charge and then carries its own energy.
  It restarts at local midnight, after gaps or after a restart. The model applies
  the same solar and household power, inverter limits, charge taper, efficiency
  and reserve. The household's actual appliances and EV use stay fixed. HECS
  makes its live recommendations using the **actual** battery reading. The
  resulting estimate cannot reproduce how a fully autonomous controller would
  have adapted to a different charge history.
- The credit uses the lowest nonnegative replacement cost implied by the cheapest
  forecast buy price over the next day at the start of the run, divided by charge
  efficiency. Negative replacement prices are valued at zero. Credit is accumulated
  from differences in changes of stored energy. An unresolved meter mismatch
  affects this estimate.
- HECS discards partial windows. A sample gap over 90 seconds, invalid readings,
  clock reversal, a battery model change, missing live prices or a period of
  control or testing breaks the calculation. Demand charges require a separate
  billing-period simulation and pause this comparison. Rejected intervals record
  observed breaks. Unobserved downtime and disabled periods can be longer.
- Only closed intervals are retained in the last 30 local calendar days. The
  hours field is matched intervals divided by twelve. Check the first and last
  time, rejected count and measured hours together. A short or intermittent
  sample may contain only cheap or only expensive periods. Earlier totals remain
  visible while the comparison is paused. After changing plans or settings, avoid
  attributing the entire rolling total to the latest configuration.

## Find missing energy

**Balance error** sums the absolute difference between incoming and outgoing AC
energy at each sample. It requires a separate configured household power reading
for the whole comparison. If HECS had to derive load from the other meters,
it cannot use that same identity to verify the result. A configured sensor that
itself calculates a residual also cannot provide an independent check.

**Battery error** is reported stored-energy change minus the change predicted
from AC charge and discharge. A persistent deviation warrants checking units,
battery capacity, signs, clock alignment, idle losses and where the meters sit
relative to the inverter. Positive and negative errors can cancel. Compare the
registers separately before drawing a conclusion. See [battery calibration](battery-calibration.md).

**Solar headroom** in the five-minute report pairs overlapping import and charging
with later solar export during the same uninterrupted day. Each kWh is paired at
most once. This is an opportunity to investigate. The battery may have had to
charge early to meet a deadline or avoid a shortage. The value cannot be counted
as money saved.

## Weather, backup and rooms

**Plan and reason** includes a weather scenario. It takes the planner's lower
solar and higher base-load multipliers, holds scheduled work fixed, and plays
the selected schedule forward. It reports the change in imports, projected
imports at the most expensive rate, solar spill, minimum charge and available
AC charging space now. There is no highest-price premium on a flat plan.
A storm reserve is treated as unavailable. This is a stress test and carries
no probability guarantee. A later replan can change the result.

With **Protect against peak prices** selected on a fixed plan the horizon can
extend to 48 hours when the solar forecast reaches the second day or there is no
solar system. Otherwise the usual 36-hour horizon applies. Check the reported
horizon and the quality of the forecasts. A frozen slot schedule cannot certify
a future departure, pump runtime or room comfort.

**Backup time** assumes the current base load continues, with a minimum assumed
load of 200 W and no further PV. Its attributes separate AC energy above the
selected reserve from energy held above the physical floor for backup. Neither
proves that any particular circuit is backed up. **Room forecasts** compares
half-hour predictions with the last measured temperature. See [room forecasts](room-forecasts.md).

## Which comparison should I use?

| Display | Appropriate question |
| --- | --- |
| Five-minute comparison | Would the battery decisions made at the time have cost less during matched intervals? |
| Daily test run | What did the earlier hourly comparison conclude over qualifying whole days? It uses averaged power and energy prices, without incremental wear. |
| Replay | How much could an alternative battery schedule have saved with hindsight? |
| Savings with solar and battery | What is the estimated benefit of the installed equipment compared with buying the load from the grid? |
| Cheapest power plan | What would the measured imports and exports cost on the other available plans? |

Open **Cheapest power plan** and inspect `complete_periods` for this month so far,
the previous calendar month and the previous 90 days. These reprice the same
complete local days on each plan. Check the coverage and exclusion reason.
A daylight-saving transition can have 23 or 25 hours. Incomplete days, missing
live price evidence, unsupported demand charges and boundaries that cannot
be represented with hourly rows do not get invented values. Static offers use
their configured rates. A retrospective comparison is not an invoice spanning
changes in tariff, eligibility or equipment.

## Before switching control

Check the retail meter by tariff band, include fixed fees when comparing plans,
and compare at least one billing period covering hot, cloudy and mild days.
Check forecast errors, battery throughput, comfort degree-hours, car readiness,
pool runtime, outages and all manual interventions. Keep one controller per
device. Test the hand-back with simulated devices first. An inverter remaining
in a forced state requires independent verification even if a service succeeded.

See the [energy model and comparison studies](energy-model.md) for more detail.
