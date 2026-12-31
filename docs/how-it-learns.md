# How it learns

You do not need to read this to use HECS. It is here for people who want to know what is in the
box.

A simple average gets a real house wrong. A holiday wipes out a month of habits, one bad sensor
reading spoils a week, and a Saturday looks nothing like a Tuesday. Most of what follows is about
those cases.

![How EWMA + HECS learns](images/learning.svg)

The equations are in [maths and physics](maths-and-physics.md). How to test a savings claim is in
the [energy model](energy-model.md).

## The average that forgets

Almost everything HECS knows is an *exponentially weighted moving average*, EWMA for short:

> new guess = old guess + a small part of (today − old guess)

With a small part of one seventh, last week counts most, last month a little, and last winter not
at all. HECS adds a few rules that a real house needs:

- **The first days count for more than later ones**, so a new house learns fast. The limit on
  how far one day can move the guess holds then too, so an odd first day wears off slowly: after a
  week about a fifth of the difference can still be there.
- **Silly readings are capped** before they are used. A sensor that jumps to 999 teaches nothing.
- **One day can only move the guess so far.** A holiday does not erase your habits.
- **Score first, learn second.** HECS writes down how wrong it was *before* it learns from the
  answer. Otherwise every model looks perfect.

## Learning mode

HECS starts in learning mode. Nothing is controlled until you turn it on. Selling battery power is
a separate switch and is off too.

In learning mode it does everything except act. It reads your meters, learns your hours, scores the
forecasts, makes the plan and tells you what it would do. The **Mode** sensor shows where it is:

| Mode | When |
| --- | --- |
| **Learning** | Fewer than 7 days learned, or fewer than 3 days since you installed it, or something is wrong |
| **Ready for control** | 7 days learned, 3 days watched, and **Health** says all good |
| **In control** | You turned **Control** on |
| **Watching only** | **Watch only** is on. See below. |

The 7 days can be done on the first day, because HECS reads up to 60 days of history from Home
Assistant when it starts. The 3 days are for you, to read the plan and see whether you agree.

Nothing is locked. Turn **Control** on sooner if you like. Turn it off and HECS lets go of the
battery at once and goes back to advising.

### Watch only (monitoring mode)

Learning mode ends when you turn on **Control**. **Watch only** never ends. Turn it on under
*Your house* when something else runs the battery, such as Amber SmartShift or the battery's own
app. Then:

- HECS hands back, once, anything it started itself. The battery goes back to self-use, and a
  car or load that HECS switched on is switched off. After that HECS sends nothing at all.
- **Control** cannot be turned on. HECS says why if you try.
- The **Mode** sensor says *Watching only*.
- Every car and load status starts with *Watching only*, and says what HECS would have done, for
  example *Watching only: spare sun could charge it now*. Advice for the battery ends with
  *(advice only: watching only)*.
- Everything else goes on: learning, the plan, the advice, the nightly score and the plan
  comparison.

Your own automations run a car or a load? See
[how to tell HECS about it](loads.md#a-home-that-keeps-its-own-automations).

The **Latest plan score** sensor keeps two averages: `score_when_hecs_ran` with
`days_hecs_ran`, and `score_when_others_ran` with `days_others_ran`. A day counts for HECS only
if **Control** was on when the day began and still on when it was scored. So you can run
SmartShift for a month, HECS for a month, and compare the two scores.

## What it learns

| What | How |
| --- | --- |
| **Your hours** | 24 averages for each day of the week, beside 24 for all work days and 24 for all weekends and holidays |
| **Cold and heat** | How much more you use for each degree below 16 °C and above 24 °C |
| **Each solar forecast** | How much it promises too much or too little, and how far off it is |
| **Shade** | Which hours really get sun |
| **The battery's real size** | By counting kWh over long, steady discharges |
| **The battery's losses** | Energy in against energy out over a month |
| **How close it was last night** | The lowest level of the night sets a safety margin |
| **The building** | See [house physics](physics.md) |
| **How wrong it all is** | This decides how careful the plan is |

Only *your* use is learned. Car charging, and pool pumps, hot water and other loads that HECS can
switch, are taken out first. Air conditioning stays in: HECS learns how much more you use when it
is cold or hot. A car or a load that HECS only watches stays in too. Days when the house is set to
**Away** or **Guests** do not change your normal pattern.

### Seven days, not two

A Saturday with the pool cleaner, the washing and everyone home is not a Sunday. Wednesday may be
the day someone works from home. So HECS keeps a pattern for each day of the week.

A pattern seen once means little. Until a day has been seen a few times, HECS mixes it with the
pattern for all work days or all weekends. After one Saturday, Saturday has a fifth of the say.
After four, half. After a few months it is nearly all Saturday. A public holiday on a weekday
counts as a Sunday. The **Forecast confidence score** sensor shows `days_by_weekday`, Monday first.

### Today so far

Some days the house runs above its pattern all day: visitors, a sick child at home, a heatwave
the forecast missed. The obvious fix is to scale the rest of the day by how the morning went. That
can help in one home and hurt in another, so HECS does not just switch it on.

Every evening it tries the idea on the day that just ended: would scaling the afternoon by the
morning have been closer? Only once that has won on your house, over at least a week, does HECS
use it. Even then it halves the difference, keeps it within reason and lets it fade over the
evening. The **Forecast confidence score** sensor shows `today_so_far_on` and `today_so_far_ratio`.

### Is it better than a simple guess?

A forecast should beat "the same as last Monday", or it is not earning its keep. HECS scores
both every day. `load_vs_simple_guess` on the **Forecast confidence score** sensor says how much of
the simple guess's error HECS removes: 0.3 means 30 % better. Below zero means the simple guess is
winning, and that is worth an issue.

**Until it has learned**, HECS assumes a house that uses 18 kWh a day and a forecast that is 25 %
off. If your recorder has history, HECS reads up to 60 past days on its first start and skips most
of this.

Historical hourly averages can combine imports and exports within an hour.
If a meter reports both directions as a single signed value, this can understate
historical costs. After setup, HECS samples every 30 seconds and totals each
direction separately.

### Learning the battery

The label says 10 kWh. The truth is often less, and falls with age. HECS measures it from long
charges and discharges that each move the level by at least 40 points, over the last 60 days. It
needs at least seven of each that agree, and three of each that move 55 points or more. Each
direction must cover at least five different days and varied conditions.

Until then HECS plans with the size you gave it. The **Battery size estimate** sensor shows the
measurement so far, and its `confirmed` attribute says whether HECS uses it. See
[how HECS measures the battery](battery-calibration.md).

### How charging slows near full

A battery takes less and less power as it fills. A plan that counts on full power up to 100 %
promises more than the battery will take. So HECS learns the real curve, in steps of 5 %.

It only believes a minute when the battery was clearly offered more than it took: the battery is
charging, nothing holds it back on purpose, and the house sells power for that whole minute. What
the battery took then is its limit at that level. Five such minutes set a step. A busy battery, a
load that starts, or a level that jumps teaches nothing.

The plan and the car both use the curve, so the car does not wait for spare sun that a full
battery is no longer taking. **Charging slows from** shows the level where the battery first takes
less than 90 % of its rating. It stays unknown until there is enough to say.

### How careful to be with the sun

A solar forecast gives a middle figure and a poor-day figure. Planning on the middle runs the
battery flat on the days the sun falls short. Planning on the poor figure buys power that was
not needed. So HECS keeps a careful figure between the two and tunes it each night.

The aim is a figure that the real sun beats on about four days in five. It starts halfway. A day
that fell short moves it towards the poor figure. A day that beat it moves it back, a little at a
time. Days when the panels were held back, for example by a selling limit, say nothing about the
forecast and are skipped.

The plan itself looks at a poor, an expected and a good day. After 7 days have been counted, all
three get less sun when the careful figure is below where it started, and more when it is above.
While it is where it started, the expected day is the forecast itself.

**Solar forecast hit rate** shows how often the sun beat the figure over the last 30 days. It
stays unknown for the first 7 days. Around 80 % is the aim. This needs solar.

### When the car leaves

If you turn on **Be ready for when it usually leaves** for a car, HECS learns when it drives off.
It looks at departures between 04:00 and 14:00, one habit for each day of the week, and keeps the
last 8 of each. After 3 on a weekday it knows that day, and has the car charged 15 minutes before.
Until then it uses **Ready by**. The car's **Status** sensor shows `usual_leave` for each known day
and `ready_by_used` for the time the plan uses now.

Some cars stop reporting their level while they sleep. When the level is stuck or missing during
a charge, HECS carries it on from the energy put in, and `level_estimated` says so. A sudden jump
in the level is doubted for a while before it is believed.

### Always-on use

The lowest steady use in the small hours is the house doing nothing: fridges, standby, routers,
a pool chlorinator. It runs every hour of the year, so it is often the biggest single cost, and a
rise is an early sign of a fault.

HECS takes the lowest steady use between 01:00 and 05:00 each night. **Always-on use** is the
typical value over the last 7 nights, in watts. Its attributes give the kWh and the cost for a
year. The cost uses the average price of a normal weekday in each of the next 12 months. On a plan
with live prices it uses the average of the live prices of the last 28 days, and it stays unknown
until HECS has seen three prices for each hour of the day.

The figure stays unknown until three nights have been seen. After 14 days without a good night it
goes back to unknown. If the last week is at least 20 % and 30 W above the three weeks before, HECS
can tell you once, if you chose that alert. If a lot runs in your home at night, you can choose
other hours of the day under **Your house** in **Configure**. The figure then starts again, and
needs three days with the new hours.

A cold week can lift the figure too, when a heater runs at night. If HECS knows the temperature
outside, it learns how much of the use follows the weather and compares both periods at the same
temperature. When it has not yet seen enough nights as cold or as hot as the last week, it waits and
says nothing. The attribute **Part that follows the weather** shows the watts it found.

### Heating and cooling without a meter

After 40 full days with a known outside temperature, HECS looks for use that grows as it gets colder
or hotter outside. If it finds some, **Top saving** lists it with the outside temperature where it
starts, the kWh a day for each degree and what it cost over the days measured, up to a year. It is
use that no car or load in HECS accounts for: a heater, a heated floor, a towel rail, or an air
conditioner without its own meter. The amount is what it costs, not what you would save. HECS cannot
say which device it is. Days on which a car charged that HECS only watches are left out, and so are
days set to away or guests.

A car or hot water on a cheap night rate runs at night too, but it is not always on. So HECS takes
these off first:

- cars and loads that HECS can switch
- cars and loads that HECS only watches, by what their own power meter reads
- a load that runs while its switch says off, when its own power meter shows it. HECS remembers
  this for a week after the last such run

These stay in the figure:

- anything you have not told HECS about
- a watched car that has neither a power meter nor a plug sensor
- air conditioners
- appliances on a smart plug

HECS 2.1.10 and older counted the cars and loads that HECS only watches. If you have one, the
figure starts again after the update, once, and needs three new nights. For a load that runs while
its switch says off, that happens when HECS first sees it run.

The figure is only as good as the meters. A night needs at least three good hours to count, and HECS
leaves an hour out when it cannot trust it:

- The meter of a watched car or load gives no reading.
- The meters of the cars and loads show more than the whole house used. One of them is then wrong,
  or shows use from somewhere else.
- A watched car charges and HECS cannot tell how much it takes, or the sensor for its plug or its
  place gives no reading. Without a power meter, each hour in which the car charges is left out. If
  the plug sensor does not say whether it charges, each hour with enough use for a slow charge is
  left out. Without a sensor for the plug and the place, HECS takes it that the car charges at home.
- A load HECS can switch has no reading from its switch or its meter, and the house uses enough for
  it to be running. This lasts for one day at most, and does not apply if the load was off at its
  last reading.
- A load ran in the last week while its switch said off, and now its meter is silent and the switch
  does not say on. Those hours stay out until a week after the last such run.

If the switch says on and only the meter gives no power, HECS leaves the hours out for a day, counted
from the last power it read. After that it takes off the power you typed for the load.

Many meters report only a change, so a quiet meter that last showed next to nothing still counts. If
the load was switched on after that and the house uses enough for it to run, the meter may be broken,
and HECS leaves the hours out for a day. A new reading in that day means the load is resting, and HECS
doubts the meter again a week later at the earliest. No reading means it takes off the power you
typed. Loads without a reading that together use less than a fifth of what the house uses do not
matter, so HECS keeps those hours.

The plan still counts on the cars and loads that HECS only watches, because they use power that it
cannot move.

## How it plans

Every five minutes HECS cuts the next 36 hours, sometimes 48, into half hours. For each one it
knows the price, the expected sun and the expected use. It then works backwards from the end and
asks, for each half hour and each battery level: what is the cheapest thing to do from here?

This is called *dynamic programming*. It finds the best answer for the numbers it was given,
without trying every combination one by one.

The choices are: self-use, hold, charge at one third, two thirds or full power, and export if you
allow it.

### House rules

- **Doing nothing wins ties.** Buying has to be clearly worth it.
- **Losses count.** If a tenth is lost in the battery, power at 25 cents is really 28 cents by the
  time you use it.
- **Later is better, but not last.** When several cheap hours would do, HECS leaves the early ones
  free in case the sun does the job, and keeps away from the last half hour in case something goes
  wrong.
- **What is left over has a value.** Otherwise the plan would empty the battery at its last half
  hour.

### How careful to be

This is the part that makes the biggest difference.

Running out at 45 cents hurts. Having some 6-cent power left over hardly matters. A plan that
only looks at the expected day is too hopeful.

So HECS plans for three days at once: a poor day with less sun and more use, the expected day,
and a good day. How far apart they are comes from how wrong the forecasts have been lately in
your house. Every choice is judged by what it would cost on average across the three, and the
expected day counts most. Buying a little extra tonight costs a few cents on the good day and
saves a lot on the poor one, and the sum shows that. If your prices are close together, the three
days cost almost the same and the plan stays near the forecast.

Before version 1.2, HECS planned for one day that was worse than normal. Tried on six kinds of
pretend house, the three-day way was never worse and was a little better in most. The numbers and
their limits are in the [developer notes](../dev/README.md#which-way-of-being-careful-is-best).

On top comes the safety margin, which is never under 5% of the battery. If the battery
came close to its reserve while power was dear, the margin grows at once. On a plan with one
price any low level counts. It shrinks slowly: only after two weeks without growing, at most once a
week, and only when the last five nights were all easy.

### Hindsight

Each night HECS plans the finished day one more time, now with the sun and the use that really
came. That gives three numbers: what you paid, the least the day could have cost, and what it
would have cost with no planning at all. This needs a home battery: without one there is nothing
to plan again, and the three sensors below are not made.

| Sensor | What it tells you |
| --- | --- |
| **Latest plan score** | How much of the saving that was possible HECS won, from 0 to 100 |
| **Missed on last scored day** | The gap in money. Two parts teach: lost by running short and buying dear power, and lost by buying or keeping more than the day needed. The rest has other causes, such as timing, and teaches nothing. |
| **Latest review** | The main cause in one sentence, such as *there was 30% less sun than forecast* |

The split is the lesson. After days that ran short, the poor day counts for more in the next
plans. After days where power was bought for nothing, it counts for less. One day moves this by a
few percent at most, it has fixed limits in both directions, and a day that went well changes
nothing. The **Latest plan score** sensor shows the current value as `caution`: 1 is neutral.

On a flat price there is nothing to win by planning, so no score is given.

### Cars and pumps

A car set to **Ready by a set time**, and a load set to
**Enough every day, at the best time**, become jobs: so many kWh, done by this time. HECS books the most
urgent first into its cheapest half hours, counting spare sun at what you would have been paid for
it. A car is booked at full power, so a half hour with a little sun and a lot of grid power counts
as dear. Then it plans the battery again around them, so that your battery does not empty itself
into the car.

### Then it acts, and looks again

HECS does only the first step of the plan. Five minutes later it makes a new one. It also plans at
once when a price changes, a new forecast arrives or you change a setting. A wrong forecast for
tonight gets corrected many times before tonight comes.

## Did it work?

| Sensor | What it tells you |
| --- | --- |
| **Forecast confidence score** | 0 to 100 %. How much the forecasts have earned, from days learned and how close they were. Expect a low number at first. [It stays at 0%](troubleshooting.md#the-forecast-confidence-score-stays-at-0). |
| **Estimated solar and battery saving today**, **Estimated solar and battery saving this month** | What the same house would have paid without solar and battery, minus what you paid |
| **Missed this month** | What you paid above the cheapest price of each day. It counts all power you bought, also use that cannot move, so few homes reach zero on a plan with changing prices. On a plan with one price it is always zero. |
| **Solar forecast error**, **House forecast error** | How far off a normal day is |

HECS keeps 400 days of hourly history for this, in its own file.

## Why not let AI do it?

HECS calculates the plan locally. A language model can offer a second estimate
of tomorrow's solar and base demand. Compare them with your meters before
deciding whether to allow a small adjustment. The AI has no device controls.

On each complete day, HECS adds the absolute solar error and absolute base
demand error. It divides that total by measured solar plus base demand, with
a 1 kWh minimum denominator. Each new error has a 20% weight after warm-up.
After ten paired days the relative improvement can earn up to half the
forecast weight. Each component can move up or down by at most 20%.
The dashboard also shows separate mean errors in kWh over the previous
30 completed days. A cost replay checks whether a forecast change helped.

[Choose a provider, compare costs and see the limits](ai-comparison.md).
[Bill reading](wizard.md) and [voice questions](automations.md#ask-by-voice)
are separate features.

The sums behind this are in [maths and physics](maths-and-physics.md).
