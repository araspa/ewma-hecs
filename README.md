<p align="center">
  <img src="docs/images/logo.svg" alt="EWMA + HECS" width="420">
</p>

<h3 align="center">A home energy manager for Home Assistant that learns your house.</h3>

<p align="center">
  <a href="docs/install.md">Install</a> ·
  <a href="docs/wizard.md">Set-up guide</a> ·
  <a href="docs/inverters.md">Inverters</a> ·
  <a href="docs/chargers.md">Cars and chargers</a> ·
  <a href="docs/power-plans.md">Power plans</a> ·
  <a href="docs/troubleshooting.md">Help</a>
</p>

## What the names mean

| | Stands for | What it does |
| --- | --- | --- |
| **EWMA** | **E**xponentially **W**eighted **M**oving **A**verage | The learning. An average that cares more about last week than last winter. It is how this learns your house. |
| **HECS** | **H**ome **E**nergy **C**ontrol **S**ystem | The deciding. Every five minutes it plans the next 36 hours and picks the cheapest way to run your house. |

EWMA learns. HECS decides. You install them as one integration.

## What it is

I built this for my own house, then rewrote it so it fits yours.

HECS looks at your solar panels, your battery, your car, your power plan and tomorrow's
weather. Then it answers one question, over and over: **what is the cheapest way to run
this house for the next day and a half?**

It buys just enough cheap power to get you through, and leaves room in the battery for the
sun. It charges the car and runs the pool pump when power is free or cheap. It tells you in
plain words what it is doing and why.

It runs entirely inside your own Home Assistant. There is no account and no subscription,
and nothing about your house is sent to me.

![The Energy dashboard that HECS builds for you](docs/images/dashboard.png)

## Is this for me?

It is a good fit if you have Home Assistant and at least one of these:

- solar panels
- a home battery
- an electric car you charge at home
- a power plan with cheap and expensive hours, or prices that change through the day
- a pool pump, electric hot water or air conditioning that could run at a better time

You do not need all of them. Every house is different, so HECS works out what yours has and
builds itself around that. Nothing you do not own shows up anywhere.

| What you have | What you get |
| --- | --- |
| Solar, a battery and an inverter HECS can drive | Everything. The full plan, and HECS carries it out. |
| Solar and a battery, but no way to drive the inverter | The same plan as advice. Cars and loads still run on spare sun. |
| Solar, no battery | Spare sun goes to the car, pool, hot water and air-con. Forecasts, costs and savings. No battery entities at all. |
| A battery, no solar | Buys in the cheap hours to cover the dear ones, when the price gap beats the battery's losses. No solar entities at all. |
| No solar and no battery, but prices that change | The cheapest hours for the car and your loads, and an answer to "when should I start this?" |
| No car, no pool or no air-con | Nothing about them appears. Add them later and they do. |
| A pool pump or air-con with only an energy meter on it | HECS watches it, counts its hours and tells you when it is a good time to run it. You press the button. |
| A car HECS cannot start or stop | It is watched, and kept out of what HECS learns about the house |

It is probably **not** for you if you have one flat price, no solar and no battery. There
would be nothing to move to a better time.

## What it looks like

| Set-up asks one thing at a time | The plan is always on show |
| --- | --- |
| ![The set-up wizard](docs/images/wizard.png) | ![The plan picture](docs/images/plan.png) |

### One card to run it

<img src="docs/images/control.png" alt="The HECS control card" width="380" align="right">

Ask for it with one action, `hecs.get_control_card`, and paste it into any dashboard. It
shows:

- the mode it is in, and how many days of learning are left
- what it is doing right now, and why, in one sentence
- every switch you can press
- where the power is going: sun to house, sun to battery, battery to house, grid to house
- each car and each load

It is built from what your house has. No battery means no battery rows. No car means no car
rows. [How to add it](docs/dashboard.md#the-control-card).

<br clear="right">

## Why I built it

I have an ordinary house with solar panels, a big battery, electric cars, a pool and a power
plan with three or four prices a day.

My first version was the automation most people write: *charge the battery in the cheap
hours*. It worked, and it wasted money. On sunny days the battery was already full of bought
power when the free power arrived, so I sold the sun for next to nothing. On cloudy days it
had not bought enough, and the house ran out in the most expensive hours.

The right amount to buy was different every night. It depended on how much sun was coming,
how hot or cold it would be, what day of the week it was, whether the cars were home, and
how wrong the forecast usually is. No fixed rule could know that.

So the house had to learn it.

![How HECS works](docs/images/how-it-works.svg)

### My setup

So you know what this grew up on:

- A **Fronius GEN24** inverter with a **BYD** battery
- **Tesla**, through the **Tessie** integration
- A **pool pump** and **air-con** with nothing on them but energy meters. No smart switch.
  HECS watches them, counts their hours and tells me when to run them.
- A **time-of-use plan** from Synergy in Western Australia
- The **Bureau of Meteorology** for the weather

My house still runs the older private version that this was rewritten from. Since December
2026 this public version runs beside it in **Watch only**: it reads the same meters, plans and
keeps score, and controls nothing. It has not driven my own gear yet. That is next, and I will
say so here when it has.

### EWMA, in plain words

EWMA stands for *exponentially weighted moving average*. It is an average that cares more
about last week than about last winter.

Say your house usually uses 2 kWh between 6 pm and 7 pm, and today it used 3. HECS does not
throw away what it knew, and it does not ignore today either. It moves its guess a little
way towards today. Do that every day, for every hour, and the guess follows your life: new
baby, new fridge, darker evenings, somebody working from home. One strange day barely moves
it. A real change moves it within a week or two.

HECS uses this idea for how much power the house uses each hour, for how much each solar
forecast tends to promise compared with what your roof delivers, and for how wrong its own
guesses have been.

### HECS, the part that decides

HECS stands for *home energy control system*. It is the controller around those averages.
Every five minutes it tries out the ways the next 36 hours could go, half an hour at a time,
and picks the cheapest one that still keeps the house running. Then it does only the first
step, looks again, and corrects itself.

![How spare sun is shared out](docs/images/spare-sun.svg)

That is the usual order, and it is how my own house runs. The home battery does not hand the
sun over in one jump: from 80 % to 95 % full it gives the cars a growing part, so a car comes on
gently while the battery still fills. You can put your own house in a different order under
[Who gets the spare sun](docs/wizard.md#who-gets-the-spare-sun).

### What my house taught it

Most of the code exists because something went wrong once. These lessons are built in:

- **Too much hope is the expensive mistake.** If the forecast says too much sun, you buy
  dear power in the evening. If it says too little, you waste a few cents. HECS leans to the
  safe side, and only as far as your own prices justify.
- **Measure the house, not the meter.** A car that charged last night must not teach the
  house that Tuesdays are huge. Cars, pool pumps and other things HECS runs are taken out
  before it learns.
- **No reading is not a zero.** When a sensor goes missing, HECS says so and hands the
  battery back to the inverter. It never guesses that silence means everything is fine.
- **An order is not a fact.** Inverters and chargers sometimes say yes and do nothing. HECS
  checks the power meter, tries again, and tells you if it still did not happen.
- **Only switch off what you switched on.** If you start the pool pump or the car yourself,
  HECS leaves it alone.
- **Label size is not real size.** My battery was sold as 44 kWh and measured 36 to 41. HECS
  measures yours.
- **A house stores heat.** Outdoor temperature alone explained about a fifth of how my house
  warmed and cooled. Adding sun through the windows explained more than half. That is why the
  air-con advice looks at the sun as well as the thermometer.
- **AI can have an opinion, not the controls.** You can let an AI guess tomorrow. HECS
  scores it against its own guess the next day. It moves nothing unless you allow it, and
  then only while it keeps beating the forecast made here. It never touches the inverter.
- **Mark your own homework.** Every night HECS plans the finished day again, this time
  knowing the sun and the use that really came. The gap is what a better guess would have
  saved, and it decides how careful the next plan is.
- **A number that looks normal can be hours old.** A weather feed that froze still shows
  24 degrees. HECS checks when a reading last arrived, not only what it says.

## What it does

**Battery**

- Plans self-use, hold, charge and (only if you allow it) export, 36 hours ahead
- Buys only what the sun will not cover, in the cheapest hours
- Prefers to buy late in the cheap window, so a sunny surprise can still do it for free
- Weighs a poor day, the expected day and a good day, and picks what is cheapest across
  all three
- Looks back every night at what a perfect plan would have cost, and gets more or less
  careful from what it finds
- Keeps your reserve, and a higher one when a storm warning is on
- Learns the real size, the real losses and how low the battery gets overnight
- **Backup time left**: how many hours the battery would carry the house right now
- Follows an export limit that changes during the day, from a sensor your network or
  inverter gives you

**Your house's week**

- Learns your use for each of the seven days, not just workdays and weekends. Saturday with
  the pool cleaner and the washing is not Sunday.
- A new day borrows from the workday or weekend pattern until it has been seen a few times,
  so it is sensible from the first week
- Public holidays on a weekday run like a Sunday
- Can scale the rest of today when the house is running hot or cold, but only once that has
  beaten the plain forecast on your house. On most houses it stays off, and it says so.
- Scores its own load forecast against a simple guess, the same day last week, so you can see
  whether the clever part is earning its keep

**Sun and weather**

- Its own forecast from [Open-Meteo](https://open-meteo.com), no account needed
- Adds Solcast, Forecast.Solar and any other forecast your Energy dashboard can use
- In Australia it points you at the **Bureau of Meteorology** integration, and uses it for the
  temperature and the sky when Open-Meteo is off or not answering
- Scores every forecast every day and trusts the good ones more
- Learns the shade on your roof, hour by hour
- Tells you when a panel string looks dead or weak

**Cars**

- Charges from spare sun, changing the charge speed as clouds pass
- Takes its turn in an order you choose: home battery, then cars, then the rest, unless you
  say otherwise
- Or finishes by a time you pick, using the cheapest hours
- Handles more than one car, and will not overload your main breaker
- If you allow it, tops a car up from the home battery, with energy the house will not need
  before the sun is back
- Measures the real size of the car's battery from its own charges
- Tells you when the car's power sensor and the house meters disagree
- Works with most chargers through your own switch, number or actions

**Pool, hot water, air conditioning and anything on a switch**

- Runs on spare sun, in cheap hours, or a set number of minutes a day at the best time
- No switch, only an energy meter? It still watches, counts the hours and tells you when to
  run it

**Cooling and heating the house early**

- Learns how fast your house warms up and cools down, from the outdoor temperature and the
  sun through the windows
- Cools or heats a little early when that saves money. Spare sun first, including sun the
  battery does not need. Then cheaper power ahead of a dear period.
- It does not empty the battery to cool early. The same energy runs the air-con later with
  less of it leaking out through the walls.
- If the battery already holds enough to carry the air-con through the dear hours, it skips
  buying power to cool early. The **Spare in the battery** sensor shows what is left over.
- Tells you whether the air-con is worth running now, later or not at all
- Stops the air-con it started while a smoke or gas alarm you chose is on
- Can get an empty house ready, but only on sun that would be sold and once the battery is
  full

**Money**

- Today's and this month's cost, and what the solar and battery saved
- How far you were from a perfect month
- "What if I had a bigger battery?" and "Would another plan be cheaper?", answered from your
  own history. With a battery it also shows what each plan could cost with the battery timed
  for that plan, and in Perth the Synergy plans are compared without you adding them.
- What each appliance run cost

**An AI, if you want one**

- Guesses tomorrow every evening and is scored against HECS the next day
- Earns a small say in the forecast, only if you allow it and only while it is the better
  guesser
- Writes two sentences about each finished day: what happened and one thing to try
- Reads your power plan out of a bill you paste in, and shows it to you before anything is
  saved
- Answers questions through Assist: why the battery is charging, what the plan is, when the
  cheapest time is, how yesterday went, why the car is not charging
- It never controls the battery. The loop that does runs at home, on sums, and gives the
  same answer to the same question every time.

**Being useful**

- Starts in learning mode and tells you when it is ready
- **Watch only** (monitoring mode) if Amber SmartShift or another app runs the battery: HECS
  plans and scores every day without taking control, and keeps the scores apart so you can
  compare
- Says what it is doing and why, in one sentence
- Builds an Energy dashboard and a control card for you, using only built-in cards
- Shows where the power is going right now, flow by flow
- A review of yesterday in one sentence, if you have a home battery
- Alerts for the few things worth knowing, with quiet hours
- Twelve actions for your own automations, including "when is the cheapest time to run
  this?"
- An anonymous report you can paste into an issue: no names, entities, places or money

## What you need

- Home Assistant 2026.10 or newer
- Sensors for grid power and, if you have them, solar power, battery power and battery level.
  If your Energy dashboard works, you very likely have them already.
  If not, HECS can [connect to many inverters itself](docs/connect.md) and make them.
- To let HECS control the battery: an inverter it can connect to, or an integration that can
  already control yours. See [inverters](docs/inverters.md).

Cars, pumps and air conditioning always go through the integrations you have in Home
Assistant.

## Install

**From the Marketplace or HACS (easiest)**

[![Open this repository in the Marketplace or HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=araspa&repository=ewma-hecs&category=integration)

1. Press the button. On Home Assistant 2026.11 and newer it opens the built-in **Marketplace**;
   on 2026.10 it opens HACS. Or add the link yourself: in the Marketplace choose
   **Add from link**, in HACS open the three-dot menu and choose **Custom repositories**. The
   link is `https://github.com/araspa/ewma-hecs` and the type is **Integration**.
2. Install **EWMA + HECS**. HACS needs a restart of Home Assistant after the download.
3. Add the integration:

   [![Add the integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hecs)

**By hand**

1. Copy the folder `custom_components/hecs` from this repository into the
   `custom_components` folder of your Home Assistant configuration.
2. Restart Home Assistant.
3. Go to **Settings > Devices & services > Add integration** and search for **EWMA + HECS**.

More detail: [docs/install.md](docs/install.md).

## The first run

1. **Answer the questions.** The wizard fills in what it can from your Energy dashboard. Have
   a power bill near you for the prices. [Every question is explained here](docs/wizard.md).
2. **Check the readings.** The wizard shows your live numbers. If it says you are selling
   power at midnight, tick the box to flip that meter.
3. **Add your cars, pool pump, hot water and air conditioning** from the integration page.
4. **Let it learn.** It starts in learning mode. Nothing is controlled until you turn it on.
   Selling battery power is a separate switch and is off too.
5. **Read what it would do.** In learning mode HECS watches your house, learns it, and says
   what it *would* do in the *What is happening and why* sensor. See whether you agree.
6. **Turn on the Control switch** when the **Mode** sensor says *Ready for control*, or
   sooner if you are happy. The countdown is advice. It does not lock anything.
7. **Make the dashboard and the control card.** One action each.
   [Here is how](docs/dashboard.md).

### Learning mode

| Mode | What it means |
| --- | --- |
| **Learning** | HECS watches and learns. It changes nothing. The sensor counts down the days. |
| **Ready for control** | It has learned 7 days of your house, you have had 3 days to watch its plan, and nothing is wrong. Turn on **Control** when you like. |
| **In control** | HECS runs the battery, cars and loads you gave it. Turn **Control** off and it lets go at once. |

If Home Assistant has kept history for your meters, HECS learns from up to 60 past days on
its first start, so the 7 days are often done on day one. The 3 days of watching are for you.
If there is no history, it starts with careful guesses and gets better each day. Three weeks
is about what it needs to know a house well.

## What works with it

### Inverters and batteries

I have a Fronius GEN24 and a BYD battery. For every brand below I followed the
manufacturer's specs and the source code of the integrations that already drive that
inverter. They are **untested on real hardware so far**, mine included, because my house
still runs the older private version.

So start in learning mode, then [try a short charge](docs/inverters.md#test-it-safely) while
you are home. If yours works, or does not, please
[open an issue](https://github.com/araspa/ewma-hecs/issues) and tell me. I would love your
feedback, and I will update this table with what you find.

**Straight over your home network, with nothing else to install.** The wizard can search for
these and set them up. [Step by step, with SolaX and iStore guides](docs/connect.md).

| Brand | Reads | Controls | Tested |
| --- | --- | --- | --- |
| SolaX X1 and X3, generation 4 and later | Yes | Charge, hold, sell | Simulated only |
| iStore and Huawei SUN2000 with a battery | Yes | Charge, hold, sell | Simulated only |
| Fronius GEN24 | Yes | Charge, hold, sell | Simulated only |
| Sungrow SH | Yes | Charge, hold, sell | Simulated only |
| Sigenergy | Yes | Charge, hold, sell | Simulated only |
| Victron with a GX device | Yes | Charge, hold, sell | Simulated only |
| GoodWe ET, EH, BT, BH | Yes | Charge, hold | Simulated only |
| SolaX generation 3, SolarEdge, SMA and other SunSpec inverters | Yes | No | Simulated only |

**Through an integration you already have.**

| Brand | Integration it uses | Charge | Hold | Export | Tested |
| --- | --- | --- | --- | --- | --- |
| Fronius GEN24, Verto | Fronius Modbus (HACS) | Yes | Yes | Yes | From source only |
| Fronius GEN24 | Fronius (built in) | No | Yes | No | From source only |
| Sungrow SH | Sungrow SHx Modbus package | Yes | Yes | Yes | From source only |
| Sigenergy | Sigenergy Local Modbus | Yes | Yes | Yes | From source only |
| SolaX | SolaX Modbus | Yes | Yes | Yes | From source only |
| Huawei LUNA2000 | Huawei Solar | Yes | Yes | Yes | From source only |
| SolarEdge StorEdge | SolarEdge Modbus | Yes | Yes | Yes | From source only |
| Tesla Powerwall | Teslemetry or Tesla Fleet | Yes | Yes | No | From source only |
| Enphase | Enphase Envoy | Yes | Yes | No | From source only |
| GoodWe | GoodWe | Yes | Yes | Yes | From source only |
| Fox ESS | Fox ESS Modbus | Yes | Yes | Yes | From source only |
| Deye, Sunsynk, Sol-Ark | Solarman or Sunsynk | Yes | Yes | No | From source only |
| Victron | Victron GX | Yes | Yes | No | From source only |
| Growatt MIN, MOD, MIC | Growatt Server (cloud) | Yes | Yes | No | From source only |
| Anything else | Your own actions | Yes | Yes | Yes | Up to you |

AlphaESS, Solis and others work through **your own actions**. Examples are in
[inverters](docs/inverters.md#custom-actions). You can also pick **no control**, and HECS
will only advise.

**Have a BYD battery?** So do I. A BYD Battery-Box has no controls of its own. The inverter
it is wired to does the charging, so in the wizard you pick the **inverter** (Fronius, GoodWe,
Victron, SMA and so on), not BYD. What to type for its size and limits is in
[BYD batteries](docs/inverters.md#byd-batteries).

### Cars and chargers

There is no fixed list. If Home Assistant can start and stop the charging, HECS can use it.
Being able to change the charge speed makes solar charging far better.

- **Tesla.** I use **Tessie**. Tesla Fleet and Teslemetry give the same controls: a charge
  switch, a charge current, a wake button and the battery level.
- **BYD cars.** The community *BYD Vehicle* integration from HACS gives the battery level. I
  have not used it myself. Let HECS start and stop the **charger**, not the car.
- Easee, Zappi, Wallbox, go-e, OpenEVSE, OCPP chargers and more are in
  [chargers](docs/chargers.md).

### Pool pumps and air-con on an energy meter

This is my own setup. Add the load, leave *What to switch* empty and pick the power sensor.
HECS then counts its run time, keeps it in what it learns about the house, and tells you
when spare sun or cheap power could run it. For air-con it gives the same advice on cooling
early as it gives a unit it can drive. Put a smart switch on it one day and HECS can run it
for you. [More in loads](docs/loads.md#only-an-energy-meter).

### Power plans

| Plan | Hours filled in | Prices filled in |
| --- | --- | --- |
| Flat price | Not needed | You type it |
| Your own time-of-use plan | You type them | You type them |
| Peak and off-peak | A starting point | You type them |
| Free midday power (Australian Solar Sharer plans) | Yes, check your state | The free hours |
| Amber Electric, Agile Octopus, Tibber, Nord Pool | From the company's integration, filled in for you | Live, every 5 minutes for Amber |
| Live prices (ENTSO-e, Localvolts and others) | From a sensor | From a sensor |
| Synergy EV Add-On, Midday Saver, Home Plan A1 (Western Australia) | Yes | **Yes, checked against a real bill** |
| Octopus Go, Intelligent Go, Cosy, Flux (UK) | Yes | You type them |

Plans change. The Synergy prices are the only ones I have checked against a real bill.
Always compare what the wizard shows with your own. See [power plans](docs/power-plans.md).

## Staying safe

- **It starts in learning mode.** Nothing is controlled until you turn it on. Selling battery
  power is a separate switch and is off too.
- **Your inverter stays in charge of safety.** HECS sends the same kind of requests that you
  could send from Home Assistant.
- **If HECS cannot see, it lets go.** When a needed meter is missing for five minutes, it
  hands the battery back to the inverter's own self-use mode. It does the same when you stop
  Home Assistant or remove HECS.
- **If HECS cannot let go**, for example because the whole computer lost power in the middle
  of a forced charge, some inverters go back to normal by themselves and some do not. Check
  yours in [inverters](docs/inverters.md).
- **It knows your breaker.** Give it your grid connection's limit and it keeps car and battery
  charging below it. This is a convenience, not a replacement for proper electrical
  protection.

Please read [safety](docs/safety.md) before you turn control on.

## Your privacy

HECS has no account, no tracking and no server. What it learns is kept in your own Home
Assistant. So is the password of your inverter, if it needs one. The search for inverters runs
only when you ask for it and stays on your home network.

Two things can leave your house, and you can turn both off. The built-in forecast asks
Open-Meteo for the weather at a position rounded to about one kilometre, with the tilt and
direction of your panels. And the optional AI gets numbers from the AI service you choose:
energy, temperature and prices, with no names in them. It sees the names of tomorrow's
calendar events only if you pick a calendar for it, and the price lines of a bill only if you
paste one. Details: [privacy](docs/privacy.md).

## What it does not do

- It does not model **demand charges**, **tiered prices** (the first 10 kWh cheaper, the rest
  dearer) or **daily limits on free power**. If your plan has these, the plan will be good but
  the costs will be a little wrong.
- It does not talk to cars or chargers directly. It uses their integrations.
- It should not run beside another battery optimiser. Two drivers, one steering wheel. Turn
  off other battery automations, including the smart modes in your battery's own app.
- It does not handle cameras, alarms, doors or a separate temperature for every room.
- It does not trade on energy markets or join a virtual power plant.
- It does not promise savings. It shows you what it measured.

### What is not in here yet

I would rather tell you than have you find out. Four things my own house did were missing
until version 1.2: the home battery as fuel for the cars, measuring the car's battery, a
smoke alarm that stops the air-con, and cooling an empty house only on spare sun. They are
in now, and like the rest of this version they have been tested on pretend houses, not yet
on my own.

One difference is left. My house buys extra in the cheap hours for a car that is out, and
feeds it in the evening. Here the battery only gives a car what the plan already has spare.

And these are things other systems think about that HECS does not do yet:

- **How wrong the price forecast is.** With live prices, HECS trusts tomorrow's prices as
  given. It learns how wrong the sun and the house are, not yet how wrong the prices are.
- **Negative prices.** It does not turn the solar down when you would pay to export.
- **Daily limits on free or cheap power.** Solar Sharer's free hours stop at 24 kWh a day,
  and DEBS pays the evening rate on up to 50 kWh a day. HECS plans as if there were no limit.
- **Demand charges.** Some network plans charge for your highest half hour in a window.
  HECS does not cap the grid in that window yet.
- **Solar clipping.** It does not leave room in the battery for sun the inverter would cut off.
- **Charging slows near full.** It plans the same charge speed at 95 % as at 50 %.
- **One-off changes for a single half hour**, like "be at 80 % by 18:00 on Saturday".
- **Hot water as a battery.** It runs the heater at good times. It does not plan how much
  heat the tank holds.
- **When you usually drive off.** You set a ready-by time. It does not learn your weekdays.
- **Storm reserve from a weather warning by itself.** You give it a yes/no sensor.
- **A grid outage as part of the plan**, or feeding the house from the car.
- **Five-minute prices.** It plans in half hours.

If one of these matters to you, open an issue. It tells me what to build next.

## Documentation

| | |
| --- | --- |
| [Install](docs/install.md) | Marketplace or HACS, by hand, updating, removing |
| [Set-up wizard](docs/wizard.md) | Every question, why it is asked, where to find the answer |
| [Connect directly](docs/connect.md) | Find your inverter on the network. Steps for SolaX and iStore. |
| [Inverters](docs/inverters.md) | Each brand, its limits, BYD batteries, and custom actions |
| [Cars and chargers](docs/chargers.md) | Each charger, the charging modes |
| [Power plans](docs/power-plans.md) | Templates, live prices, comparing plans |
| [Forecasts](docs/forecasts.md) | Open-Meteo, the Bureau of Meteorology, Solcast and others |
| [How it learns](docs/how-it-learns.md) | EWMA, learning mode and the planner |
| [House physics](docs/physics.md) | Heat, sun and the air conditioning advice |
| [Pool, hot water, air conditioning](docs/loads.md) | Things HECS can run for you, or watch |
| [Automations](docs/automations.md) | All actions, with examples |
| [Dashboard](docs/dashboard.md) | The ready-made page, the control card and every entity |
| [Safety](docs/safety.md) | What happens when things go wrong |
| [Troubleshooting](docs/troubleshooting.md) | Messages and what to do |
| [Questions](docs/faq.md) | Short answers |
| [Privacy](docs/privacy.md) | What is stored and what is sent |
| [Credits](docs/credits.md) | The projects that taught me |

## Helping

Reports from real hardware are the most useful thing you can give me. Open an issue and say
which inverter or charger you have, which integration you use, and what happened when you
tried each mode. Attach the diagnostics file from the integration page. Names, places and
entity ids are taken out of it, but have a look before you post it.

## Licence

[MIT](LICENSE). Use it, change it, share it. It comes with no warranty. You are responsible
for what it controls in your home.

This project is not connected to any of the companies named here. Product names belong to
their owners.
