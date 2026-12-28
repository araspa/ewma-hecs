# House physics

HECS estimates how quickly the house warms or cools with the air conditioning off.
It uses this estimate to decide when pre-cooling or pre-heating may help.

## The sum

The model estimates an initial temperature change per hour from two effects.

> rate = leak × (outside − inside) + sun gain × sunlight

During a step the inside temperature moves toward equilibrium. HECS integrates
that change as an exponential and uses the remaining time in the current price
slot. People, open windows, appliances, humidity and individual zones can change
what happens. See the [equations, assumptions and tests](energy-model.md#heat-cooling-and-the-value-of-time).

## How it learns

Every half hour HECS looks at what the indoor temperature did. It uses only stretches in which the
air conditioning did the same thing throughout, and throws away jumps that no house can make.
Older lessons slowly fade, so it follows the seasons.

It also learns how many degrees an hour your air conditioning manages, for cooling and heating
apart. Until it knows, it assumes two.

This takes at least a full day of useful half hours, usually longer. Before that, HECS gives no
advice to run ahead of time. It also stops giving that advice if its forecasts of the indoor
temperature do no better than assuming nothing will change, until they improve.

**You need an indoor temperature sensor for this.** Pick one or more under **Your house** in the
settings. Living areas are best. Avoid bathrooms, garages and sensors in the sun, because their
readings mislead the model.

## What you get

**Holds its temperature** estimates the time constant in hours. Under fixed
conditions about 63% of the initial gap to equilibrium closes in that time.
HECS starts from a guess of 40 hours. The sensor stays unknown until HECS has
learned enough about your house. Air leakage, thermal mass and sensor location all affect
the estimate. It cannot measure insulation separately.

**Stays comfortable for** estimates how long the house can coast with the air
conditioning off, within the available forecast of up to twelve hours.
It needs an air conditioner added to HECS and enough learning about your house.
Missing weather leaves the advice blank.

## The advice

For each air conditioner you add, HECS gives one sentence of advice. You set the comfort limits:
*cool down to*, *too hot*, *warm up to* and *too cold*. The table shows the common ones. Others tell
you, for example, that there is no weather forecast yet, or that the target cannot be reached in
this weather.

| Advice | What it says | Meaning |
| --- | --- | --- |
| **Run** | Spare sun can help cool the house | Some available solar can run the unit. Check export value and other loads. |
| **Run** | Pre-cooling now while power is cheaper | It will get too hot later, when power costs a lot more. Run now. |
| **Coast** | Already cooled enough to coast | Let the building do the rest |
| **Idle** | The house stays comfortable by itself | It stays inside your limits for the forecast period with nothing running |
| **Idle** | Pre-cooling starts closer to the dear period | Something will be needed, but not yet |
| **Idle** | No cheaper time to run than when it is needed | Running early would save nothing. Use your air conditioning when you need it. |
| **Idle** | Too little cooling would last until the higher price | The house would warm up again before the dear period, so buying power now would not pay. |
| **Idle** | The battery covers the dear period, so no need to cool early | The battery already holds enough to run the air conditioning through the dear hours. Buying power now to cool early would only lose heat through the walls. |
| **Idle** | Still learning this house | HECS does not run ahead of time yet. It only uses spare sun when the house is already past your limit. |

In winter the same sentences talk about heating.

Keep your thermostat and manual controls for immediate comfort. A room that
is already too hot or cold sets the direction, even if the weather is about
to change. Otherwise HECS compares the forecast outdoor extremes with the
comfort limits. If a target cannot be reached under the current conditions
the model declines to schedule a new early start.

For paid preconditioning HECS looks for a later breach when the rate is above
1.3 times the current rate and more than 0.02 currency units per kWh higher.
It allows half an hour of timing margin before that dear period starts. These
rules screen opportunities. They cannot guarantee savings.

## Where the battery fits in

Spare solar can support early heating or cooling. With bought power HECS first
checks how much energy could be delivered from the battery later. The **Battery surplus forecast over the next 12 hours** reading
is stored kWh above reserve at the lowest of the
present and projected levels over the next twelve hours. Climate advice
multiplies that by one-way efficiency to get usable AC kWh. It defers a paid
early start if this covers 1.5 times the unit's estimated electrical energy
for the lead time, allowing at least half an hour of operation.

## Advice or control?

You choose. With **Control** on, set the air conditioner's mode to **Spare sun only**,
**Spare sun and cheap power** or **Enough every day, at the best time**, and HECS
follows its own advice. With Control off, in **Watch only**, or with the mode **Off**, you only get
the sentence.

HECS will never switch off air conditioning that you turned on yourself.

## Limits

- One temperature for the whole house. Room by room is a job for your thermostat.
- It does not know about open windows. If you open the house in the evening, the numbers for that
  evening are off.
- Underfloor heating is slower than this model thinks.
- Without an indoor sensor there is no advice. See [loads](loads.md#air-conditioning).
