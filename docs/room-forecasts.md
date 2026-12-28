# Room forecasts

Each configured indoor temperature sensor gets a separate forecast for the
next 30 minutes, shown in the **Room forecasts** sensor. The forecasts are for
reading only. They never change a thermostat, the house model, a schedule or
the battery plan.

## Reading the forecast

The forecast and its due time stay fixed until that observation ends.
Compare the forecast with the reading **at the due time**. The temperature
shown alongside it is the most recent measurement, which can change meanwhile.

- **Persistence** uses the room temperature at the start of the interval.
  This is the initial estimate, and the fallback when outdoor temperature or
  sunlight data are missing.
- **Model** uses the room’s learned rate of heat exchange and solar gain.
  It holds the outdoor temperature and sunlight at their starting values
  and solves the first-order heat equation for half an hour.
- A missing forecast means the sensor is unavailable or the air conditioning
  is running or unknown. A mixed heating and cooling state also interrupts
  the observation. Unmonitored equipment can still affect the reading.

The room model needs 48 accepted half-hour samples with the air conditioning
off. This can take longer than a day. A change faster than 3 °C per hour
is excluded from learning. The next forecast is made only after evaluating
the previous one. A sensor gap over five minutes, a clock reversal or a restart
discards the partly observed interval. No other room fills in for a missing
sensor.

## Checking whether the model helps

Both predictions are scored against the same measured temperature. If the
due time falls between two valid readings, the comparison uses linear
interpolation. An unexpected outcome counts against both forecasts even if
it is too abrupt to teach the model.

The two mean absolute errors are in °C. Lower is better. Skill is
`100 × (1 − model error / persistence error)`. A model error of 0.3 °C
against 0.4 °C gives 25% skill. A negative number favours persistence.
If persistence has zero error or no pairs have been scored, skill is unknown.
After at least eight pairs, HECS shows persistence whenever it has equalled
or beaten the model. The room model keeps learning. If it has lately done no better
than no change, HECS makes no model forecast and adds no new pairs until it improves.
Check the sample count before drawing conclusions.

## Measuring comfort

With both lower and upper limits available, HECS integrates measured degrees
outside that band over time, including when the air conditioning runs.
Two hours at 27 °C against an upper limit of 26 °C add two hot degree-hours.
Crossings are interpolated so only the part outside the band counts.
Cold degree-hours are tracked separately.

Observed hours give the coverage of those totals. Missing data and gaps over
five minutes add no hours. Changing the limits starts a new comfort total.
The learned parameters and completed statistics survive a restart for each
configured entity ID. Totals represent accumulated observations across
days. They do not estimate a financial saving.
