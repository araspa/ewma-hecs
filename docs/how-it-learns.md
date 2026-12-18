# How it learns

You do not need to read this to use HECS. It is here for people who want to know what is in the
box.

![How EWMA + HECS learns](images/learning.svg)

## The average that forgets

Almost everything HECS knows is an *exponentially weighted moving average*, EWMA for short:

> new guess = old guess + a small part of (today − old guess)

With a small part of one seventh, last week counts most, last month a little, and last winter not
at all. HECS adds a few rules that a real house needs:

- **The first days are a plain average**, so one odd first day does not set the tone.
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

The 7 days can be done on the first day, because HECS reads up to 60 days of history from Home
Assistant when it starts. The 3 days are for you, to read the plan and see whether you agree.

Nothing is locked. Turn **Control** on sooner if you like. Turn it off and HECS lets go of the
battery at once and goes back to advising.

## What it learns

| What | How |
| --- | --- |
| **Your hours** | 24 averages for work days and 24 for weekends and holidays |
| **Cold and heat** | How much more you use for each degree below 16 °C and above 24 °C |
| **Each solar forecast** | How much it promises too much or too little, and how far off it is |
| **Shade** | Which hours really get sun |
| **The battery's real size** | By counting kWh over long, steady discharges |
| **The battery's losses** | Energy in against energy out over a month |
| **How close it was last night** | The lowest level of the night sets a safety margin |
| **The building** | See [house physics](physics.md) |
| **How wrong it all is** | This decides how careful the plan is |

Only *your* use is learned. Car charging, pool pumps, hot water and air conditioning that HECS
knows about are taken out first. Days when the house is set to **Away** or **Guests** do not
change your normal pattern.

**Until it has learned**, HECS assumes a house that uses 18 kWh a day and a forecast that is 25 %
off. If your recorder has history, HECS reads up to 60 past days on its first start and skips most
of this.

### Learning the battery

The label says 10 kWh. The truth is often less, and falls with age. HECS counts the energy that
comes out while the level falls by at least a fifth. After seven deep, steady discharges that
agree, it trusts its own number and uses it. Until then it uses the label. The **Measured battery size** sensor
says which.

## How it plans

Every five minutes HECS cuts the next 36 hours into half hours. For each one it knows the price,
the expected sun and the expected use. It then works backwards from the end and asks, for each
half hour and each battery level: what is the cheapest thing to do from here?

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
- **What is left over has a value.** Otherwise the plan would empty the battery at the end of the
  36 hours.

### How careful to be

This is the part that makes the biggest difference.

Running out at 45 cents hurts. Having some 6-cent power left over hardly matters. So it is right
to buy a bit more than the forecast says you need. How much more depends on those two prices, and
on how wrong the forecasts have been lately.

It is the same sum a newsagent does when they decide how many papers to order. With those prices,
HECS plans for a day worse than about seven out of eight days. If your prices are close together,
it plans for an ordinary day. If your forecasts have been good, *worse* is not much worse.

On top comes the safety margin from last night. If the battery came close to its reserve, the
margin grows at once. After five easy nights it shrinks a little.

### Cars and pumps

Cars and loads in **Smart** mode become jobs: so many kWh, done by this time. HECS books the most
urgent first into its cheapest half hours, counting spare sun at what you would have been paid for
it. Then it plans the battery again around them, so that your battery does not empty itself into
the car.

### Then it acts, and looks again

HECS does only the first step of the plan. Five minutes later it makes a new one. It also plans at
once when a price changes, a new forecast arrives or you change a setting. A wrong forecast for
tonight gets corrected many times before tonight comes.

## Did it work?

| Sensor | What it tells you |
| --- | --- |
| **Trust in the forecasts** | 0 to 100 %. How much the forecasts have earned, from days learned and how close they were. Expect a low number at first. |
| **Saved today**, **Saved this month** | What the same house would have paid without solar and battery, minus what you paid |
| **Missed savings** | This month. How much better a perfect month would have been, with every cloud known in advance. Nobody reaches zero. |
| **Solar forecast error**, **House forecast error** | How far off a normal day is |

HECS keeps 400 days of hourly history for this, in its own file.

## Why not let AI do it?

A language model is slow, costs money, and cannot tell you why it chose a number. The sums above
take a moment on a small computer and always give the same answer to the same question.

But a second opinion is cheap. If you pick an AI Task entity, HECS asks it each evening to guess
tomorrow's sun and use. The next day it scores both guesses. The **AI second opinion** sensor shows
who has been closer. The plan never uses the AI's number.
