# House physics

Your house is a big, slow, leaky battery for heat. Once HECS knows how slow and how leaky, it can
answer a question that a thermostat cannot: **is it worth running the air conditioning now, or
will the house be fine without it?**

## The sum

Two things change the temperature of a room when nothing is running:

1. **Heat leaks through the walls.** The bigger the difference between inside and outside, the
   faster. This is Newton's law of cooling.
2. **Sun comes in through the windows** and on to the roof.

So, for each hour:

> change inside = leak × (outside − inside) + sun gain × sunlight

HECS learns two numbers for your house, *leak* and *sun gain*. In the house where this began, the
leak alone explained about a fifth of what the temperature did. With the sun added, more than half.
The rest is people, cooking and open doors.

It starts with a guess for an ordinary house, one that takes about 40 hours to close most of the
gap to the outside, and improves from there.

## How it learns

Every half hour HECS looks at what the indoor temperature did. It uses only stretches in which the
air conditioning did the same thing throughout, and throws away jumps that no house can make.
Older lessons slowly fade, so it follows the seasons.

It also learns how many degrees an hour your air conditioning manages, for cooling and heating
apart. Until it knows, it assumes two.

This takes at least a full day of useful half hours, usually longer. Before that, HECS gives no advice
to run ahead of time.

**You need an indoor temperature sensor for this.** Pick one or more under **Your house** in the
settings. Living areas are best. Bathrooms, garages and sensors in the sun teach it nonsense.

## What you get

**Holds its temperature** (a sensor, in hours) is a number to brag about. It is how long your house takes to
close most of the gap to the outside temperature. A caravan has a few hours. A well insulated brick
house can have more than a hundred. If you insulate the roof, watch this go up.

**Stays comfortable for** (a sensor, in hours) is how long the house stays comfortable from now with the air
conditioning off, up to twelve.

## The advice

For each air conditioner you add, HECS gives one of these. You set the comfort limits: *cool to*,
*too hot*, *heat to* and *too cold*.

| Advice | What it says | Meaning |
| --- | --- | --- |
| **Run** | Spare sun can cool the house for free | There is sun you would otherwise sell for little. Store it in the walls. |
| **Run** | Pre-cooling now while power is cheaper | It will get too hot later, when power costs a lot more. Run now. |
| **Coast** | Already cooled enough; coasting | Let the building do the rest |
| **Idle** | The house stays comfortable by itself | It stays inside your limits for the next twelve hours with nothing running |
| **Idle** | Pre-cooling starts closer to the dear period | Something will be needed, but not yet |
| **Idle** | No cheaper time to run than when it is needed | Running early would save nothing. Use your air conditioning when you need it. |
| **Idle** | Still learning this house | HECS does not run ahead of time yet. It only uses spare sun when the house is already past your limit. |

In winter the same sentences talk about heating.

**HECS is not a thermostat.** It runs the air conditioning *ahead* of time when that saves money. It
does not switch it on because you are hot right now. Your own thermostat, remote or automation
still does that, and HECS leaves it alone when it does.

HECS only runs ahead of time when later power costs at least a third more, and it starts as late
as it can. Cooling a house too early only cools the garden.

Whether the house needs cooling or heating is decided by the forecast: which limit would it break
first?

## Advice or control?

That is up to you. Set the air conditioner's mode to **Solar**, **Cheap** or **Smart** and HECS
follows its own advice. Leave it **Off** and you only get the sentence.

HECS will never switch off air conditioning that you turned on yourself.

## Limits

- One temperature for the whole house. Room by room is a job for your thermostat.
- It does not know about open windows. If you open the house in the evening, the numbers for that
  evening are off.
- Underfloor heating is slower than this model thinks.
- Without an indoor sensor there is no advice. See [loads](loads.md#air-conditioning).
