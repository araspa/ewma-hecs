# How to test whether HECS saves money

A cheaper bill for equivalent service is the objective. Count the energy left in the
battery, a car ready when needed, completed appliance work and time outside room
comfort limits. A smaller import number alone cannot tell you that the house did better.

See also the [five-minute field comparison](field-comparison.md). The examples are synthetic. The project review below
compares published designs and selected implementations. It does not benchmark one
product against another on hardware.

## Start with the meter

Keep the same local calendar, tariff version and interval convention for every run.
Split an interval at every price change and meter reset. Keep import and export
separate. When a clock changes, distinguish repeated times with their UTC offset.
Check the bill for the effective date, GST, paid export windows and eligibility.
An export register proves energy went out. Look for a corresponding credit and
agreement, as illustrated by [WA's buyback schemes](https://www.wa.gov.au/organisation/energy-policy-wa/energy-buyback-schemes)
and the [published tariff schedules](https://www.synergy.net.au/-/media/Files/PDF-Library/Standard_Electricity_Prices_Charges_brochure.pdf#page=4).
A dated schedule can be superseded.

- Interval cost in dollars is `import_kWh × buy − export_kWh × sell` with rates in
  dollars per kWh. Divide cents by 100 once. Sum unrounded values. For a whole bill
  add daily charges, demand charges, taxes and adjustments as applicable. Equal fixed
  charges cancel only when comparing the same plan over the same days.
- Convert measured energy increments on the same side of the inverter. For average
  real power, `E = P × hours`. A 2 kW load for 15 minutes uses 0.5 kWh. A counter
  reading in kWh is already energy. Never integrate it a second time. With sparse
  snapshots, flag long gaps instead of treating the last power as a full interval.
- For AC meters, check `PV + import + discharge = load + export + charge` within
  timing and meter error. Include EVs and scheduled loads once. When load is the
  residual of this equation, the same equation cannot independently validate it.
  Compare a second meter. Never mix battery DC flows and AC power without losses.
- A balanced three-phase approximation in watts is `√3 × line voltage × line amps ×
  power factor`. For one phase use `phase voltage × amps × power factor`. For unequal
  phases sum measured real power. Phase limits and available current still apply.
  Do not infer the safe current from an hourly site average.
- A demand rate per kW applies to the maximum *eligible clock-block average* under
  the contract. For a half hour that average is `kWh / 0.5 h`. Reprice the entire
  applicable period with the previous maximum. A momentary spike has a different meaning.
- Distinguish inverter clipping, export caps and self-consumption. A limited AC
  output trace may understate available sunlight. [Sandia's clipping guide](https://pvpmc.sandia.gov/modeling-guide/dc-to-ac-conversion/inverter-saturation-or-clipping/)
  explains the inverter limit. Replaying measured AC solar cannot recover all curtailed generation.

## What a stored unit is worth

Let `E` be usable stored energy in kWh before the reserve is deducted. With AC charge
and discharge measured as positive kWh, `E_next = E + ηc × charge − discharge / ηd`.
For round-trip efficiency `η`, HECS assumes `ηc = ηd = √η` unless a separate
measurement model is being tested. Apply each conversion once. The deliverable energy
above reserve is `max(E − E_floor, 0) × ηd`. Enforce charge taper, discharge power,
import headroom, export permissions and state-of-charge limits at each step.

Buying early to displace one delivered kWh costs `early / η + wear`, where wear is
the marginal cost per AC kWh discharged. With 90% efficiency, a 12 cent purchase and
2 cents of wear cost 15.33 cents delivered. A 14 cent later import is cheaper. For spare
PV, use the forgone feed-in rate or the value of its next best use. Even with zero
buyback, PV may be needed to charge the car or avoid a later import. A price spread
alone does not establish a saving. [SAM battery dispatch](https://sam.nrel.gov/images/web_page_files/sam-help-2025-4-16.pdf#page=315)
also treats cycling as a dispatch cost.

When comparing policies, show both raw cost and a closing-stock adjustment.
For equal initial charge, subtract `extra_stored_kWh × replacement_buy / ηc` from
the candidate cost. For unequal starts use the difference in *changes* in stock.
Also show a zero-value case and a different plausible refill rate. A large change in
ranking means the period is too short or the value assumption is doing the work.

## Optional peak protection

**Protect against peak prices** starts off. The [planner](../custom_components/hecs/core/planner.py)
already schedules charge, hold, self-use and export. The [optional calculation](../custom_components/hecs/core/peak.py)
adds a soft end-of-slot charge goal before a price jump. It cannot grant permission to
buy or operate equipment. A goal can still cause extra buying if control is enabled.

1. During the lower-price block, find its immediate transition to the highest price
   in the next day. Require a visible end to the peak and consecutive intervals.
   Use a single local peak day with boundaries on whole hours of the local clock. In a time zone
between whole hours, an hour of history that lies across a boundary counts in part. In zones 45
minutes off a whole hour, the learning from the hours after the peak is not used.
   Skip unsupported clock changes and blocks over 12 hours.
2. From the previous 14 local days keep at least seven matching blocks with every
   hourly row present, meeting the ledger coverage threshold and free of flagged
   unusual activity. Work backwards from zero required energy. For net AC demand
   `d > 0` add `min(d, discharge_kW × hours) / ηd`. For surplus subtract
   `min(−d, charge_kW × hours) × ηc`, with a floor of zero. A late surplus cannot
   cover an earlier deficit. Energy beyond the discharge power limit cannot be covered
   by increasing charge. Cap the requirement at usable capacity above the reserve
   after each deficit, before subtracting earlier solar. Compute the analogous quantity for the current forecast.
3. For a delivered marginal kWh, let buying now cost `c / η` and the value if used
   be `p − w`, with cheap price `c`, peak price `p` and wear `w`. With zero residual
   value, buying is worthwhile when the probability of use exceeds `c / (η × (p − w))`.
   The corresponding demand quantile is `q = 1 − c / (η × (p − w))`. This is the
   [single-period inventory trade-off](https://personal.utdallas.edu/~metin/SuNet/01inventory.pdf).
   Skip nonpositive margins. With c = 0.12, p = 0.42, w = 0.02 and η = 0.90,
   q is 2/3. For 14 observations use the 10th smallest, counting from one.
4. Use rank `min(n, ceil((n + 1) × q))`. The rank convention and the larger of the
   historical and forecast requirements are engineering choices. Add the protected
   reserve and cap the percentage at the maximum state of charge. The planner
   decides how close to get. Check projected charge alongside the goal.

### Learning from the hours after peak

If the next cheap price is visible and tariffs line up with whole recorded hours,
HECS considers extending the stored energy target. It prices each additional
stored kWh once, at the hour the home could use it, after efficiency and wear.
Unused stock is worth zero in this test. HECS compares that target with the
peak-only target on up to 14 recently completed nights. Each test uses only the
preceding 14 days to choose its target and needs at least seven usable samples.
This can require up to 28 days of history. Missing hours and unusual days do not
qualify. At least seven tests must qualify. The total advantage must stay positive
even after removing the largest single win. The current forecast also caps the
extra purchase. A mild night can therefore cancel it.

### After a high-use evening

With a visible return to cheap power, HECS compares yesterday's completed
peak against the two-week rank, the sample median and today's forecast.
Yesterday must reach the rank and exceed both the median and the forecast.
The planner then considers a repeat of that demand through the end of the
local evening. It stops at the first missing or flagged hour, at midnight, or
when the price no longer pays for a purchase in the following stress test.

Suppose the extra energy is used once in two comparable evenings and unused
energy has no value. Carrying it pays only while
`(later price − wear) × round-trip efficiency > 2 × cheap price`. This is
a conservative price test for a possible repeat, not a measured probability.
HECS uses the larger of the repeat requirement and the existing peak plus
overnight requirement. Only the difference appears as `recent_peak_buffer_kwh`
in the plan details. An isolated spike can still lead to unnecessary charging.
The repeat allowance expires when a new day replaces yesterday.

### Last cheap interval

When normal solar use would miss the economic goal, the planner prices each
eligible immediate action against the household and weather scenarios and their
respective future costs. In the last cheap interval it also checks whether a
poorer solar outcome could leave a shortfall even if the central forecast
would fill the battery. It compares a request sized to the remaining gap with
the ordinary charging presets. The same request is scored in each scenario.
The forecast can show more charging from solar than the power requested
from the inverter. This extra solar does not raise the requested power.
The final stored energy in the planning table is valued at the cheapest
import price times discharge efficiency, representing future imports displaced.
For a comparison against an existing bill, the cost of replacing an energy
shortfall can instead be estimated using the cheap price divided by charge
efficiency. Show the raw purchases too so the adjustment is visible.
Owner goals and site limits still take priority. This test estimates the value of
a target. Actual battery operation, meter timing and forecasts can differ.

The option is for stable time-of-use plans without a paid export window or demand
charge. It skips live or dynamic plans, tariff events, conflicting goals, storm
protection and owner overrides. A missing goal can be expected. It is possible for
a goal to be useful on a cloudy evening and waste money the next sunny day.
Seasonal changes, tiny samples, refill value, taper, scheduled loads and errors in
solar forecasts all violate the simple inventory assumptions. The rank is not a
calibrated confidence level. The ledger excludes controllable non-climate flexible loads from peak history. Cars that HECS
can start, stop or time are also subtracted. A car HECS only watches stays in house use. In Watch only,
the displayed plan is hypothetical.

## Heat, cooling and the value of time

A one-zone sensible heat balance is

`C dT/dt = UA (Tout − T) + Qsolar + Qinternal + QHVAC`.

Use kWh of heat per kelvin for effective capacitance `C`, kW per kelvin for `UA`
and thermal kW for each heat flow. Heating adds heat and cooling removes it.
[EnergyPlus zone and air balances](https://bigladdersoftware.com/epx/docs/24-1/engineering-reference/basis-for-the-zone-and-air-system-integration.html)
also include airflow, surfaces and moisture. HECS fits a simpler effective rate
`k = UA/C` per hour and solar gain `g` in degrees per hour at full sun. It learns
from stable off periods, then estimates the added heating or cooling rate while
running. Occupants, ventilation and internal gains contribute to the residual.
The data do not identify wall insulation, thermal mass and HVAC efficiency separately.

For constant weather and input over an interval, the initial slope is
`v = k (Tout − T0) + g × sun + active_rate`. The exact single-zone update is
`T1 = T0 + v × (1 − exp(−k Δt)) / k`. For small `k Δt`, use `−expm1(−k Δt) / k`,
with limit `Δt`. The fraction of an initial temperature difference retained after
time `t` is `exp(−k t)`. At one time constant `1/k`, about 37% remains. To move
a positive distance `D` at initial speed `s` toward a target, the time is
`−log1p(−k D / s) / k`. When `s ≤ k D` the target cannot be reached in finite time
under those conditions. Recompute across changing weather and use the true remainder
of the present slot.

A screening test for shifting a unit of useful heat or cooling is
`early_price / (COP_early × retention) < later_price / COP_later`.
Use the marginal cost of serving the load after solar and storage. For cooling a
room, use the sensible component when comparing temperature change. Compressor
cycling, humidity removal, defrost, airflow, duct losses and zoning affect this
test. [EnergyPlus coil models](https://bigladdersoftware.com/epx/docs/9-5/input-output-reference/group-heating-and-cooling-coils.html)
distinguish total and sensible output and operating conditions. HECS uses a
timing and price rule. It does not measure these coefficients from a thermostat
mode or guarantee that this inequality holds. Keep the thermostat and manual
comfort controls in charge. See [house physics](physics.md) for the actual gates.

### Check whether acting early is worthwhile

Before fitting each passive temperature observation, HECS compares the
predicted end temperature with simply retaining the initial reading. It
tracks the difference in absolute errors in degrees Celsius. Once 24
comparisons exist, predictive preconditioning needs a positive average
improvement as well as the usual minimum of 48 observations. A missing
or old indoor reading cannot justify starting the system.

With heat exchange coefficient *k* per hour, only exp(−k × hours) of an
initial temperature difference remains after that delay. For optional
preconditioning, the later price discounted by this fraction must still
justify the earlier price. This is an optimistic screen assuming equal
equipment efficiency. Actual performance depends on weather and equipment.
A confirmed minimum run can raise the near-term forecast to the observed
household draw. The forecast already contains ordinary heating and cooling.

### Match scheduling to actual equipment

A fixed-power switch needs its full rated power and a feasible minimum
run. Recheck the site budget on each start, including power requested
from other devices that the meters have yet to confirm. The battery
planner distributes its uncertainty allowance across available discharge
capacity in the peak window. An owner deadline beyond the plan stays
outside the plan until it comes into view. Both import and export price
changes trigger a new decision.

## What other projects teach us

These are design comparisons. The first four rows use selected source files.
The remaining rows use documentation and published examples. Branch links may
change as their maintainers release updates.

| Project and evidence | Applicable design | Consequence for HECS and its tests |
| --- | --- | --- |
| [EMHASS optimisation](https://github.com/davidusb-geek/emhass/blob/master/src/emhass/optimization.py) and [thermal modelling](https://emhass.readthedocs.io/en/latest/thermal_model.html) | Cost terms, end constraints and thermal inertia can be considered together. | Include cycle cost and closing charge. Subtract flexible demand once when rescheduling it. Test weather and comfort trajectories alongside money. |
| [Predbat prediction](https://github.com/springfall2008/batpred/blob/main/apps/predbat/prediction.py) and [forecast outputs](https://springfall2008.github.io/batpred/output-data/) | Distinct charge and discharge losses and alternate solar outcomes. | Check a poor-sun scenario explicitly. Record how a missed charge goal changes expensive imports. A central forecast alone hides this risk. |
| [evcc loadpoint](https://github.com/evcc-io/evcc/blob/master/core/loadpoint.go) and [modes](https://docs.evcc.io/en/features/modes/) | Minimum current, delays, priorities, session changes and departure plans. | Test unplug, tracker loss, return, current limits and pending retries. A price opportunity must respect the driver's requested departure and manual settings. |
| [FlexMeasures storage](https://github.com/FlexMeasures/flexmeasures/blob/main/flexmeasures/data/models/planning/storage.py) | Charge constraints at deadlines that fall between solver times. | Test a ten-minute remainder, a deadline just before a price boundary and unreachable targets. Show a projected shortfall. |
| [HAEO](https://haeo.io/latest/user-guide/) and [battery model](https://github.com/hass-energy/haeo/blob/main/docs/user-guide/elements/battery.md) | A schedule exposed through sensors, configurable efficiency and end value. | Keep planning separate from device permission. Show projected charge, sample count and deadline. Compare terminal values. |
| [OpenEMS](https://github.com/OpenEMS/openems/blob/develop/io.openems.edge.controller.ess.timeofusetariff/readme.adoc) | Holding energy for later differs from buying energy. | Record hold, grid charge and self-use separately. Compare meter response with the command sent. |
| [EOS](https://github.com/Akkudoktor-EOS/EOS) | Combining PV, household demand, storage, EV and thermal forecasts. | Freeze loads during a battery-only comparison. Test coordinated schedules separately with the same completed work. |
| [PV Excess Control](https://github.com/InventoCasa/PV-Excess-Control) | Appliance priorities, battery protection, variable power and deadlines. | Allocate surplus once. Repeat with a cloud transient, a pump minimum run and an EV minimum current. |
| [Versatile Thermostat](https://github.com/jmcollin78/versatile_thermostat) | Room control, operating history, open windows, occupancy and power limits. | Treat a house average as a coarse signal. Compare rooms individually and preserve equipment protection. |
| [Heat Pump Pilot](https://github.com/andox/heat-pump-pilot) | Predictive control with lag and outdoor temperature inputs. | Compare preheating against an unchanged thermostat through the recovery period. Log rebound and comfort. |
| [BOPTEST](https://github.com/ibpsa/project1-boptest) | Reproducible building test cases and performance metrics. | Hold the weather and starting conditions fixed. Report discomfort and energy alongside cost across seasons. |

## How to falsify a savings claim

1. Freeze the candidate, tariff effective dates, time zone, opening charge, forecast
   source and objective before scoring. Keep an unchanged baseline. With
   [rolling forecast origins](https://otexts.com/fpp3/tscv.html), a decision can see
   only what was available then. A forecast made using tomorrow's actual sunlight
   gives an upper bound, never a deployable result.
2. In the simulator, first replay measured dispatch. Check residuals against the
   retailer by price window. Reconcile large discrepancies, meter resets, missing
   hours, impossible night PV and coincident import and export. Retain excluded
   counts and reasons. Downsampling smooths peaks and can invent usable solar.
3. Compare identical tasks and starting charge. Report raw and adjusted money,
   peak purchases, curtailed energy, throughput, missed deadlines, control changes,
   comfort degree-hours and closing charge. Reprice battery wear and uncertain
   export credits. Report adverse days. Overlapping windows share evidence.
4. Compare the temperature forecast with simply keeping the last measurement.
   Test heating and cooling separately. For comfort, sum the degrees outside the
   occupied limits times elapsed hours. An AC mode flag alone cannot measure energy.
5. In Watch only, log forecast, goal, action, reason, settings and actual next
   interval. Include high-load, cloudy and mild days. For a later authorised field
   trial use one controller per device, a rollback plan and equivalent weather,
   occupancy and work. [NSW measurement and verification guidance](https://www.environment.nsw.gov.au/resources/energyefficiencyindustry/120990bestpractice.pdf#page=10)
   explains why a change in baseline conditions needs an adjustment.

Relevant regression cases live in [peak maths](../tests/core/test_peak.py),
[HA planning](../tests/ha/test_peak_protection.py) and
[thermal physics](../tests/core/test_thermal_physics.py). Keep actual bills,
device names, private readings and authentication material outside the repository.
