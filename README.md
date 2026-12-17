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

HECS looks at your solar panels, your battery, your car, your power plan and tomorrow's
weather. Then it answers one question, over and over: **what is the cheapest way to run
this house for the next day and a half?**

It buys just enough cheap power to get you through, and leaves room in the battery for the
sun. It charges the car and runs the pool pump when power is free or cheap. It tells you in
plain words what it is doing and why.

It runs entirely inside your own Home Assistant. There is no HECS account and no
subscription, and nothing about your house is sent to us.

![The Energy dashboard that HECS builds for you](docs/images/dashboard.png)

## Is this for me?

HECS is a good fit if you have Home Assistant and at least one of these:

- solar panels
- a home battery
- an electric car you charge at home
- a power plan with cheap and expensive hours, or prices that change through the day
- a pool pump, electric hot water or air conditioning that could run at a better time

You do not need all of them. HECS asks what you have and hides the rest. It can also watch
and advise without controlling anything, which is how it starts.

It is probably **not** for you if you have a flat price, no solar and no battery. There
would be nothing to move to a better time.

## What it looks like

| Set-up asks one thing at a time | The plan is always on show |
| --- | --- |
| ![The set-up wizard](docs/images/wizard.png) | ![The plan picture](docs/images/plan.png) |

## What I built, and why

This began in one ordinary house with solar panels, a big battery, electric cars, a pool
and a power plan with three or four prices a day.

The first version was the kind of automation most people write: *charge the battery in the
cheap hours*. It worked, and it wasted money. On sunny days the battery was already full of
bought power when free power arrived, so the sun was sold for next to nothing. On cloudy
days it had not bought enough, and the house ran out in the most expensive hours.

The right amount to buy was different every night. It depended on how much sun was coming,
how hot or cold it would be, what day of the week it was, whether the cars were home, and
how wrong the forecast usually is. No fixed rule could know that.

So the house had to learn it.

![How HECS works](docs/images/how-it-works.svg)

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

HECS is the controller around those averages. Every five minutes it tries out the ways the
next 36 hours could go, half an hour at a time, and picks the cheapest one that still keeps
the house running. Then it does only the first step, looks again, and corrects itself.

![How spare sun is shared out](docs/images/spare-sun.svg)

### What one real house taught it

Most of the code exists because something went wrong once. These lessons are built in:

- **Too much hope is the expensive mistake.** If the forecast says too much sun, you buy
  dear power in the evening. If it says too little, you waste a few cents. HECS leans to the
  safe side, and only as far as your own prices justify.
- **Measure the house, not the meter.** A car that charged last night must not teach the
  house that Tuesdays are huge. Cars, pool pumps and other things HECS knows about are taken
  out before it learns.
- **No reading is not a zero.** When a sensor goes missing, HECS says so and hands the
  battery back to the inverter. It never guesses that silence means everything is fine.
- **An order is not a fact.** Inverters and chargers sometimes say yes and do nothing. HECS
  checks the power meter, tries again, and tells you if it still did not happen.
- **Only switch off what you switched on.** If you start the pool pump or the car yourself,
  HECS leaves it alone.
- **Label size is not real size.** A battery sold as 44 kWh measured 36 to 41. HECS measures
  yours.
- **A house stores heat.** Outdoor temperature alone explained about a fifth of how that
  house warmed and cooled. Adding sun through the windows explained more than half. That is
  why the air conditioning advice looks at the sun as well as the thermometer.
- **AI can have an opinion, not the controls.** You can let an AI guess tomorrow. HECS
  scores it against its own guess the next day and never obeys it.

Then it was rewritten from scratch so it fits any house, not just that one.

## What it does

**Battery**

- Plans self-use, hold, charge and (only if you allow it) export, 36 hours ahead
- Buys only what the sun will not cover, in the cheapest hours
- Prefers to buy late in the cheap window, so a sunny surprise can still do it for free
- Keeps your reserve, and a higher one when a storm warning is on
- Learns the real size, the real losses and how low the battery gets overnight

**Sun**

- Own forecast from [Open-Meteo](https://open-meteo.com), no account needed
- Adds Solcast, Forecast.Solar and any other forecast your Energy dashboard can use
- Scores every forecast every day and trusts the good ones more
- Learns the shade on your roof, hour by hour
- Tells you when a panel string looks dead or weak

**Cars**

- Charges from spare sun, changing the charge speed as clouds pass
- Or finishes by a time you pick, using the cheapest hours
- Handles more than one car, and will not overload your main breaker
- Works with most chargers through your own switch, number or actions

**Pool, hot water, air conditioning and anything on a switch**

- Runs on spare sun, in cheap hours, or a set number of minutes a day at the best time
- Learns how fast your house warms up and cools down, then says whether the air conditioning
  is worth running now, later or not at all

**Money**

- Today's and this month's cost, and what the solar and battery saved
- How far you were from a perfect month
- "What if I had a bigger battery?" and "Would another plan be cheaper?", answered from your
  own history
- What each appliance run cost

**Being useful**

- Says what it is doing and why, in one sentence
- Builds an Energy dashboard for you using only built-in cards
- Alerts for the few things worth knowing, with quiet hours
- Ten actions for your own automations, including "when is the cheapest time to run this?"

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

**With HACS (easiest)**

[![Open this repository in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=araspa&repository=ewma-hecs&category=integration)

1. Press the button, or in HACS open the three-dot menu, choose **Custom repositories**, add
   `https://github.com/araspa/ewma-hecs` and pick **Integration**.
2. Download **EWMA + HECS** and restart Home Assistant.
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
4. **Leave control off for a few days.** HECS starts in watch-only mode. It plans and
   explains but changes nothing. Read the *Why* sensor and see whether you agree.
5. **Turn on the Control switch** when you are happy.
6. **Make the dashboard.** One action gives you a ready-made page.
   [Here is how](docs/dashboard.md).

If Home Assistant has kept history for your meters, HECS learns from up to 60 past days on
its first start. If not, it starts with careful guesses and gets better each day. Three weeks
is about what it needs to know a house well.

## What works with it

**An honest word about testing.** The idea was proven in one house, but this public version is
a rewrite. Every inverter entry below was written from the makers' documents and the source
code of the integrations and projects that know that inverter. **None of them has been
confirmed on real hardware with this version yet.** Start in watch-only mode, then
[try a short charge](docs/inverters.md#test-it-safely) while you are home. If yours works, or
does not, please open an issue so this table can say so.

### Inverters and batteries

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

### Cars and chargers

There is no fixed list. If Home Assistant can start and stop the charging, HECS can use it.
Being able to change the charge speed makes solar charging far better. Notes for Tesla,
Easee, Zappi, Wallbox, go-e, OpenEVSE, OCPP chargers and more are in
[chargers](docs/chargers.md).

### Power plans

| Plan | Hours filled in | Prices filled in |
| --- | --- | --- |
| Flat price | Not needed | You type it |
| Your own time-of-use plan | You type them | You type them |
| Peak and off-peak | A starting point | You type them |
| Free midday power (Australian Solar Sharer plans) | Yes, check your state | The free hours |
| Live prices (Amber, Octopus, Nord Pool, ENTSO-e and others) | From a sensor | From a sensor |
| Synergy EV Add-On, Midday Saver, Home Plan A1 (Western Australia) | Yes | **Yes, checked against a real bill** |
| Octopus Go, Intelligent Go, Cosy, Flux (UK) | Yes | You type them |

Plans change. The Synergy prices are the only ones checked against a real bill. Always
compare what the wizard shows with your own. See [power plans](docs/power-plans.md).

## Staying safe

- **Nothing is controlled until you turn it on.** Selling battery power is a separate switch
  and is off too.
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

Only two things can leave your house, and you can turn both off: the built-in forecast asks
Open-Meteo for the weather at a position rounded to about one kilometre, with the tilt and
direction of your panels; and the optional AI second opinion sends a few numbers to the AI
service you choose. Details: [privacy](docs/privacy.md).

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

## Documentation

| | |
| --- | --- |
| [Install](docs/install.md) | HACS, by hand, updating, removing |
| [Set-up wizard](docs/wizard.md) | Every question, why it is asked, where to find the answer |
| [Connect directly](docs/connect.md) | Find your inverter on the network. Steps for SolaX and iStore. |
| [Inverters](docs/inverters.md) | Each brand, its limits, and custom actions |
| [Cars and chargers](docs/chargers.md) | Each charger, the charging modes |
| [Power plans](docs/power-plans.md) | Templates, live prices, comparing plans |
| [Forecasts](docs/forecasts.md) | Open-Meteo, Solcast and others |
| [How it learns](docs/how-it-learns.md) | EWMA and the planner |
| [House physics](docs/physics.md) | Heat, sun and the air conditioning advice |
| [Pool, hot water, air conditioning](docs/loads.md) | Things HECS can run for you |
| [Automations](docs/automations.md) | All actions, with examples |
| [Dashboard](docs/dashboard.md) | The ready-made page and every entity |
| [Safety](docs/safety.md) | What happens when things go wrong |
| [Troubleshooting](docs/troubleshooting.md) | Messages and what to do |
| [Questions](docs/faq.md) | Short answers |
| [Privacy](docs/privacy.md) | What is stored and what is sent |
| [Credits](docs/credits.md) | The projects that taught us |

## Helping

Reports from real hardware are the most useful thing you can give. Open an issue and say
which inverter or charger you have, which integration you use, and what happened when you
tried each mode. Attach the diagnostics file from the integration page. Names, places and
entity ids are taken out of it, but have a look before you post it.

## Thanks

HECS stands on years of work by the Home Assistant energy community. Ideas and hard-won facts
came from Predbat, EMHASS, evcc, HAEO, Solcast PV Forecast, Solar Optimizer, EV Smart Charging,
the Sungrow and Huawei integrations and many more. No code was copied from them. The full list,
with licences, is in [credits](docs/credits.md).

Weather data by [Open-Meteo.com](https://open-meteo.com).

## Licence

[MIT](LICENSE). Use it, change it, share it. It comes with no warranty. You are responsible
for what it controls in your home.

This project is not connected to any of the companies named here. Product names belong to
their owners.
