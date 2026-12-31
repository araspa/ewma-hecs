<p align="center">
  <img src="docs/images/logo.svg" alt="EWMA + HECS" width="420">
</p>

<h1 align="center">Are you getting the most from your solar and battery?</h1>

<p align="center">
  <strong>EWMA + HECS V2 for Home Assistant</strong>
</p>

<p align="center">
  <strong>HECS</strong> is a <em>home energy control system</em>. It plans when to charge your battery and car,
  and when to run hot water, the pool pump and air conditioning.<br>
  <strong>EWMA</strong> is how it learns your home. It is an <em>exponentially weighted moving average</em>:
  an average where recent days count more than old ones.<br>
  <a href="#how-hecs-works">How the two work together</a>
</p>

<p align="center">
  <a href="#install-in-three-steps">Install HECS</a> ·
  <a href="#compare-before-handing-over-control">Try Watch only</a> ·
  <a href="#what-works-with-it">Check compatibility</a> ·
  <a href="#documentation">Guides</a> ·
  <a href="https://github.com/araspa/ewma-hecs/releases/latest">Latest release</a>
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=araspa&amp;repository=ewma-hecs&amp;category=integration"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open HECS in the Marketplace or HACS on your Home Assistant"></a>
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=hecs"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Add the HECS integration to your Home Assistant"></a>
  <a href="https://my.home-assistant.io/redirect/integration/?domain=hecs"><img src="https://my.home-assistant.io/badges/integration.svg" alt="Open the HECS integration on your Home Assistant"></a>
</p>

<p align="center">
  <a href="#licence">PolyForm Noncommercial from v1.0.0</a> ·
  <a href="AI_POLICY.md">AI and code reuse</a>
</p>

<p align="center">
  <a href="docs/images/hecs-home.png"><img src="docs/images/hecs-home.png" width="820" alt="HECS Overview in Watch only. A two-car solar home drawing 4.8 kW beside a comparison of metered and modelled battery costs."></a>
</p>

<p align="center">
  Simulated example · <a href="#read-the-dashboard">See the dashboard gallery</a>
</p>

You charge your battery overnight while power is cheap, and by sunrise it is full. At midday the
panels make more than the house can use, so you sell the rest for less than you paid to fill the
battery. The next day is cloudy, and that same overnight charge is what gets you through the evening
peak.

So how much should you buy tonight? That is the question HECS works on. Every five minutes it takes
your prices, the solar forecast and what it has learned about your house, and plans the next hours,
usually 36 of them. The plan covers the battery, the cars, hot water, the pool pump and the air
conditioning, in the order you set, and it tells you in plain English why it chose what it did.

It is free for personal, non-commercial use, and it runs inside your own Home Assistant.

## What HECS does differently

- **You can try it before you trust it.** In Watch only it touches nothing. It writes down the battery
  plan it would have used and puts the estimated cost next to what your meter says you paid. If the
  system you have now is cheaper, it shows that too.
- It has one order for the whole home. You decide who gets spare sun first, so the battery and the
  car do not both chase the same 3 kW.
- It buys a little more than it thinks you need. Running short at the dear price costs more than a
  small surplus, so there is a safety margin, and your own nights decide how big it is.
- It is made for Australian bills. Pick a published plan, one of the three Synergy plans in Perth,
  or type your prices. Then see whether another plan would have cost less with your own use.
- A missing reading stays missing. It is shown as unknown and left out of the totals. Counting it
  as zero would make every figure after it wrong.
- It gives the battery back. Shut down Home Assistant normally, or disable or delete HECS, and the
  inverter gets control again. If that fails, HECS tries again and tells you. A power cut or a crash
  gives it no chance to.
- AI is off at first. If you turn it on it starts by only comparing, and its estimated fees are
  counted against it. It never controls the battery.

## Who built it, and how

I have been a developer since 1994. HECS started as something I needed at home, where solar, a
battery and electric cars all have to share one connection to the grid.

By April 2026 a private version was already running my solar and cars, and it still runs my battery
today. HECS is that work rebuilt so it can run in somebody else's house, with a set-up, a safety
guide and none of my own wiring in it. Since 19 December 2026 the public version has been running
beside the private one at home, in Watch only, in the same house and the same weather. It has not
taken over yet. It has to show me it is better first, which is the same test I suggest you give it.

I build it and  used Claude Code to help me and bug check. Very little
software is purely hand-typed now, and I would rather say so than have you wonder. They made the work
faster, and they helped most with the slow part: hunting for bugs, checking the sums, maths, physics and writing
tests. How HECS should behave, what it may touch and what is safe enough to release are my decisions.

Please don't take my word for any of it. The code is here, the sums are
[written out with worked examples](docs/maths-and-physics.md), and at version 2.3.0 there are more
than 6,800 automated tests in 439 files. What is still unproven is written down too. One inverter link,
the Fronius GEN24, has passed hold and charge
[on real equipment](docs/inverters.md#what-has-been-tested-on-real-equipment). Selling, and every other
make, still has to be shown.

## Compare before handing over control

Already using an energy manager? Keep it running. Choose **Watch only** during setup, and HECS leaves
control with your present system and records the battery decisions it would have made with the
forecasts it had at the time.

Open **Costs** and find **Metered vs modelled** on the HECS Energy dashboard. For each matched
five-minute interval, HECS compares your measured energy cost with the estimated cost of its battery
plan. It accounts for energy left in the battery and any wear cost you set.

The comparison holds actual EV and appliance use fixed, and it pauses on demand-charge plans. Check
the matched hours and the gaps before you draw a conclusion. These are
[simulated estimates](docs/field-comparison.md), and what you save on a real bill can differ.

## Read the dashboard

Open **Overview → HECS**. See which car is charging and where the solar
is going. Select a reading to check its source in Home Assistant.
The [power flow card](docs/dashboard.md#power-flow-card) uses the equipment
you configure. Add a circuit meter to see what an individual appliance draws.

All screenshots use simulated data. Select a picture to see it at full size.

<p align="center">
  <a href="docs/images/power-day.png"><img src="docs/images/power-day.png" width="368" alt="Midday. Solar supplies 4.8 kW to the home, charges the battery at 2.4 kW and exports 600 W. Car 1 is charging and Car 2 is away."></a>
  <a href="docs/images/power-night.png"><img src="docs/images/power-night.png" width="368" alt="Evening in dark mode. The battery supplies 2.6 kW and the grid supplies 1.1 kW. Car 2 is charging."></a>
</p>

<p align="center">
  Power now, at midday and in the evening.
</p>

### What changes over the next 36 hours?

Follow the bands on the left from power sources to destinations. Wider bands
carry more power. On the right, compare battery level with electricity prices,
solar and demand. **Inspect forecast intervals** gives you the figures for a
specific time.

![Energy dashboard showing current power paths beside the 36-hour plan](docs/images/dashboard.png)

### What did it cost? When will the car be ready?

Open **Costs** to compare the same hours under two battery plans.
The example below shows a modelled difference of A$8.32 over 336 hours.
Open **Cars** to check the target against actual charging progress.

<p align="center">
  <a href="docs/images/costs.png"><img src="docs/images/costs.png" width="368" alt="Simulated Costs view. A$92.48 metered and A$84.16 modelled over matched hours."></a>
  <a href="docs/images/cars.png"><img src="docs/images/cars.png" width="368" alt="Simulated charging history, current level of 68% and target of 80%."></a>
</p>

### Why is one phase busy when the grid total looks low?

A car may draw from one line while solar exports on another. Open **Cars** or
**Energy > Devices** to compare the current on each line with the power reaching
the car. **View readings** opens the underlying sensor.

<p align="center">
  <a href="docs/images/phase-monitor.png"><img src="docs/images/phase-monitor.png" width="820" alt="Simulated phase monitor. Line two carries 24 amps, line three exports 1.34 kilowatts and the charging car receives 3.68 kilowatts."></a>
</p>

Simulated example. [Set up phase monitoring](docs/chargers.md#phase-monitoring)
to see measured current, optional voltage and signed power. A suggested line
needs three consistent starts. Only you can confirm the mapping.

### Which loads can wait? Who has control?

**Devices** shows the room forecast, flexible loads and their priorities.
**Control** shows the operating mode, battery reserve and safety checks.

<p align="center">
  <a href="docs/images/devices.png"><img src="docs/images/devices.png" width="368" alt="Room temperatures, car, pool pump, water heater and appliances"></a>
  <a href="docs/images/control.png"><img src="docs/images/control.png" width="368" alt="Control permissions, reserve settings, forecasts and safety checks"></a>
</p>

### On a phone

<p align="center">
  <a href="docs/images/compact.png"><img src="docs/images/compact.png" width="250" alt="Compact HECS card with live power paths and costs"></a>
  <a href="docs/images/phone.png"><img src="docs/images/phone.png" width="172" alt="Energy in dark mode at a width of 320 CSS pixels"></a>
</p>

[Add a standalone card](docs/dashboard.md#power-flow-card) ·
[Use the compact controls](docs/dashboard.md#the-control-card)

## How HECS works

![How HECS works](docs/images/how-it-works.svg)

**EWMA** is how it learns. It stands for *exponentially weighted moving average*: an average that
cares more about last week than last winter. One strange day barely moves it. A new fridge, or
someone working from home, moves it within a week or two.

**HECS** is how it decides. It stands for *home energy control system*. Every five minutes it tries
the ways the next hours could go (usually 36), half an hour at a time, and picks the cheapest one
that keeps the house running. It does only the first step, then looks again.

[The maths and physics](#the-maths-and-physics) at the end of this page shows the sums behind both,
and [how it learns](docs/how-it-learns.md) goes through the learning step by step.

## Does an AI forecast actually help?

**Skip and use local forecasts** is the default. HECS plans without an AI
account. To try a second forecast, open **AI second opinion** during setup or
under **Configure**. Follow the guide for your provider or select an existing
Home Assistant AI Task. Start in **Compare only**.

HECS shows how much higher or lower each forecast error was on the same days.
An improvement in solar can coincide with worse demand predictions. Check the
separate cost estimate to see whether a different battery schedule would have
cost less after estimated provider fees.

<p align="center">
  <img src="docs/images/ai-comparison.png" width="490" alt="Simulated comparison of local and AI forecasts. Solar and demand errors are shown separately, with estimated fees and coverage.">
  <br><em>Simulated example. Results depend on your tariff, meters and forecast quality.</em>
</p>

[Choose a provider, set limits and read the results](docs/ai-comparison.md) ·
[Check what leaves Home Assistant](docs/privacy.md)

## Is it for me?

You can start with a single flexible load, such as an EV or a hot water system.
HECS uses the equipment you configure and builds an Energy dashboard, a control
card and, if you add a car, a Cars page.

| What you have | What you get |
| --- | --- |
| Solar, a battery and an inverter HECS can drive | The full plan, carried out for you |
| Solar and a battery, no way to drive the inverter | The same plan as advice. Cars and loads still run on spare sun. |
| Solar, no battery | Spare sun goes to the car, pool, hot water and air-con. Forecasts, costs and savings. |
| A battery, no solar | It buys in the cheap hours to cover the dear ones, when the price gap beats the battery's losses |
| No solar, no battery, prices that change | The cheapest hours for the car and your loads |

It is probably not for you if you have one flat price, no solar and no battery. There is nothing
to move to a better time.

## From watching to control

HECS starts in learning mode with control off. **Watch only** locks control off,
including manual battery tests. You can keep using it that way indefinitely.

If you decide to try control, read the [safety guide](docs/safety.md) first.
Disable any other battery controller before leaving Watch only. The following
steps issue real commands to supported equipment.

1. **Test the battery control.** HECS requests a short hold and charge, plus a sale
   if you allow it. It checks the meter response and releases the battery.
2. **Try control for 24 hours.** HECS runs the self-test first if needed, then
   hands control back automatically at the end of the trial. Review how many
   commands the inverter followed.
3. **Enable ongoing control** when you're comfortable with the results. Selling
   from the battery requires separate permission.

## Staying safe

- It starts by watching. Nothing is controlled until you turn it on. Selling from the battery
  is a separate switch, and it is off too.
- Your inverter stays in charge of its own safety. HECS sends the same kind of requests you
  could send from Home Assistant.
- Every setting HECS raises or lowers for a while (your export limit, the car's own charge
  limit, the hot water temperature) is put back afterwards, also after a restart. If you change
  one by hand, your value wins.
- If HECS cannot see, it lets go. If the computer loses power in the middle of a forced charge,
  some inverters go back to normal by themselves and some do not. Check yours.

Please read [safety](docs/safety.md) before you turn control on.

## Install in three steps

You need Home Assistant 2026.10 or newer. Use the built-in Marketplace from
2026.11, or HACS on 2026.10. See the [installation guide](docs/install.md)
for manual installation and updates.

Use the repository link below. HECS is available by link and is outside the default catalogue.

1. **Open HECS in the Marketplace or HACS.** Press this button:

   [![Open HECS in the Marketplace or HACS on your Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=araspa&repository=ewma-hecs&category=integration)

   You can also open **Settings > Marketplace**, choose **Add from link** and
   paste `https://github.com/araspa/ewma-hecs`.
2. **Install it.** In the Marketplace, press **Install**. Home Assistant takes you straight to the
   set-up. If it asks for a restart first, restart. In HACS, press **Download** and restart. Then
   press this button, or go to **Settings > Devices & services > Add integration** and search for
   **EWMA + HECS**.

   [![Add the HECS integration to your Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hecs)

3. **Answer the questions.** The set-up fills in what it can from your Energy dashboard. For
   your prices, have a bill near you. In Australia you can pick your plan from a list
   instead, except in the Northern Territory (see
   [Find my plan](docs/features.md#save-money)). In parts of regional Western Australia another
   company sells the power: type the prices from your bill.

Already set up? This button opens HECS in your Home Assistant:

[![Open the HECS integration on your Home Assistant](https://my.home-assistant.io/badges/integration.svg)](https://my.home-assistant.io/redirect/integration/?domain=hecs)

Once setup is complete, open Home Assistant as an administrator and refresh.
A notification gives the [location of the HECS tab](docs/dashboard.md).
On an editable Overview, look for **HECS** along the top. When Overview
is built in or managed in YAML, open **HECS** in the sidebar.

<p align="center">
  <a href="docs/images/wizard.png"><img src="docs/images/wizard.png" width="460" alt="Setup checks the direction of the meter readings before the plan starts."></a>
</p>

You also need sensors for grid power and, if you have them, solar power, battery power and
battery level. If your Energy dashboard works, you very likely have them. If not, HECS can
[connect to many inverters itself](docs/connect.md) and make them.

## How HECS is tested

Every change has to pass ten [automated checks](https://github.com/araspa/ewma-hecs/actions/workflows/ci.yml)
before it goes in. They cover the planner, service responses, settings and safety rules. The
[browser checks](dev/visual_check.py) exercise the generated views in Home Assistant. The separate
[Home Assistant smoke suite](dev/smoke.py) exercises **19 scenarios** with
simulated equipment, including a missing meter, a manual override and a restart
while charging.

**A simulated month.** `dev/race.py` runs three identical pretend houses through the same
weather, with a forecast that is wrong by up to a fifth. The controllers are the real HECS
code. Cost of 28 days with version 2.2.0, without the daily supply charge:

| House | January | July |
| --- | ---: | ---: |
| Timers: the battery looks after itself, the rest runs on habit | $139.66 | $310.28 |
| HECS runs the battery only | $139.79 | $287.83 |
| HECS runs the battery, the car, the pool pump and the hot water | $51.85 | $174.67 |

Read the middle row too. In summer, on these prices, HECS running the battery alone did no
better than the battery's own settings. The saving came from moving the big loads into the
sun. The car got the same energy and the pool ran the same hours in all three houses. This is
one made-up house on one made-up plan. It is good for comparing two versions of the code. It
does not predict your bill.

**Being careful with the forecast.** `dev/backtest.py` runs six pretend houses through 45 days,
twice, with forecasts that are wrong the way real ones are. The three-day way HECS has planned
since 1.2 kept **96.0%** of the saving a perfect plan would have made. The 2.0.0 version, which
tunes its own caution from how the forecast really did, also kept 96.0%. No planning at all
kept 0%. The whole gain of the three-day way was about four cents a day, so this picks a
method. It says nothing about a bill. The details and limits are in [dev/README.md](dev/README.md).

**Checking your own setup.** Historical replay uses the weather and demand that
actually occurred. That gives it the benefit of hindsight. For a comparison
using decisions recorded before the outcome was known, use
[Watch only](#compare-before-handing-over-control).

**Hardware support.** Inverter connections are based on manufacturer specifications
and integration documentation. Simulation cannot confirm the behaviour of a physical
device. See [inverter checks](docs/inverters.md#test-it-safely) before enabling control.

## What you get

The full list is long, so it has its own page: [everything HECS does](docs/features.md). The short
version:

- A plan for the battery that covers the [dear hours at the lowest cost it can find](docs/features.md#save-money),
  with a goal by a set time if you want one, daily limits on free or cheap power, demand charges,
  and prices that change every 5 or 15 minutes.
- [Care for the battery](docs/features.md#protect-the-battery-and-the-house): your reserve, a storm
  reserve, a self-test before control, and a way to step aside when something else is steering.
- [Cars](docs/features.md#cars) on spare sun, on cheap power, ready by a time, or charging now for a set
  number of hours or kWh.
- [Hot water, the pool pump and air conditioning](docs/features.md#spare-sun-and-loads) on whatever sun
  is left.
- [Plain answers](docs/features.md#understand-your-power): what today cost, what you paid above the
  cheapest price of each day, how much sun was lost, what the always-on load costs a year, and whether
  another plan would be cheaper.
- An Energy page, a Cars page and a small control card, set up for you.

### Privacy

- No HECS account, no tracking, no HECS server.
- What it learns stays in your own Home Assistant and its backups.
- The plan finder never sends your postcode, and sends nothing about you or your house.
- The weather forecast asks Open-Meteo for a position rounded to about a kilometre. You choose this
  on the **Sun forecast** page if you have solar, or on **Your house** if you do not, and you can
  turn it off there.
- The optional AI gets your energy figures, plus tomorrow's event names if you pick a calendar for
  it, and the price lines of a bill if you paste one. A name or an address on such a line can get
  through (see [privacy](docs/privacy.md)). The AI never controls the battery.

## What it will not do

- **Demand charges: whole half hours or none.** The battery covers whole half hours of the
  window. It does not hold the house at a set kW through a window it cannot cover in full.
- **Find my plan does not cover the Northern Territory.** Its plans are not in the published plan
  data, so type the prices from your bill. Find my plan is for Australia only. Demand charges,
  controlled load, discounts and fees in a published plan are not carried over; the form tells
  you which.
- **The replay is an upper bound.** It knows the weather and the use that really happened. Real
  forecasts are never perfect, so real savings will be lower. The test run has no such head
  start, so trust it over the replay.
- **The test run follows a battery model, not your battery.** It uses the battery size, power
  limits and losses HECS has for your battery. A day with a restart or a gap in the meters is
  left out.
- **Stopping exports on negative prices needs a writable export limit.** Your inverter must have
  an export limit setting that Home Assistant can change. Without one, HECS cannot stop the
  selling.
- **The AI never drives the inverter.** It can offer a forecast for tomorrow. Only if you switch
  that on, and after 10 scored days in which it beat the forecast made at home, can it nudge
  the forecast, by at most a fifth. The loop that controls the battery is plain
  sums.
- **It can be told when the grid is off.** Give it a sensor, and it starts no car or appliance
  until the grid is back. This is not backup protection.
- **It is not a certified device.** Your inverter, your breakers and your electrician stay in
  charge of safety. The breaker limit in HECS is a convenience, not protection.
- **Savings are estimates.** The comparison shows metered and simulated costs separately.
- It should not share the battery with another optimiser. It steps aside when it sees one, but
  turn the other one off if you want HECS in charge.
- It does not talk to cars or chargers directly. It uses their Home Assistant integrations.
- It models one daily limit on a buying price period, such as free power up to 24 kWh a day. It
  does not model limits by month or bill, or more than one price step. It does not trade on
  energy markets or join a virtual power plant.

### Not in here yet

- Hot water planned as a heat store. It can run the heater for a set time each day, in cheap
  hours or on spare sun, and boost it on spare sun. It does not yet work out how much heat the
  tank holds, loses or will need.
- A grid outage as part of the plan, or running the house from the car. If you give it a sensor
  that shows the grid is off, cars and flexible loads wait. A storm reserve can hold
  charge back when a warning comes. HECS does not work out how much a likely outage would need.
- Appliances and cars booked in five-minute steps. The battery plan can follow a price that
  changes every 5 or 15 minutes, if you turn on **Plan in the steps of my price**. Bookings are
  still for at least half an hour, and a plan with a demand charge keeps half-hour steps.
- A proven limit for each phase. A [phase limit](docs/chargers.md#phase-limit) can lower a car
  when one phase is busy. It is off until you turn it on, it is not yet tested in a real
  three-phase home and it is not a safety device.
- Languages other than English.
- Proof on a real inverter for each connection. [Only the Fronius GEN24 has been
  tried](docs/inverters.md#what-has-been-tested-on-real-equipment), which is why the battery
  self-test comes first. If yours works, add it to the list.

If one of these matters to you, [open an issue](https://github.com/araspa/ewma-hecs/issues). It
tells me what to build next.

## What works with it

- **Inverters and batteries.** SolaX, iStore, Huawei, Fronius GEN24, Sungrow, Sigenergy,
  Victron and GoodWe straight over your home network. Many more through the integration you
  already have, including Tesla Powerwall, Enphase, SolarEdge, Fox ESS, Deye, Sunsynk and
  Growatt. Anything else through your own actions. Brand by brand, with what has been tested:
  [inverters](docs/inverters.md).
- **Cars and chargers.** No fixed list. If Home Assistant can start and stop the charging, HECS
  can use it. Being able to change the charge speed makes solar charging far better.
  [Cars and chargers](docs/chargers.md).
- **Power plans.** Flat, time of use, free midday power, live prices from Amber, Octopus, Tibber,
  Nord Pool and others, and the Australian published plans. [Power plans](docs/power-plans.md).

Always compare the prices HECS shows with your own bill.

## Documentation

| | |
| --- | --- |
| [Everything HECS does](docs/features.md) | The full list, up to date with 2.3.0 |
| [Install](docs/install.md) | Marketplace, by hand, updating, removing |
| [Set-up guide](docs/wizard.md) | Every question, why it is asked, where to find the answer |
| [Connect directly](docs/connect.md) | Find your inverter on the network |
| [Inverters](docs/inverters.md) | Each brand, its limits, and custom actions |
| [Cars and chargers](docs/chargers.md) | Each charger, the charging modes, the two limits |
| [Power plans](docs/power-plans.md) | Templates, live prices, Find my plan, demand charges |
| [Forecasts](docs/forecasts.md) | Open-Meteo, the Bureau of Meteorology, Solcast and others |
| [How it learns](docs/how-it-learns.md) | EWMA, learning mode, the planner |
| [House physics](docs/physics.md) | Heat, sun and the air conditioning advice |
| [Pool, hot water, air conditioning](docs/loads.md) | Things HECS can run for you, or watch |
| [Automations](docs/automations.md) | Every action, with examples |
| [Dashboard](docs/dashboard.md) | The ready-made page, the Cars page, the control card and every entity |
| [Five-minute comparison](docs/field-comparison.md) | Reading the results, coverage and limitations |
| [Battery calibration](docs/battery-calibration.md) | Measurements, confidence and wear costs |
| [Room forecasts](docs/room-forecasts.md) | Temperature predictions and accuracy |
| [Energy model](docs/energy-model.md) | The model behind the comparison, with its assumptions |
| [Maths and physics](docs/maths-and-physics.md) | Each sum in plain words, with a worked example and what it leaves out |
| [Safety](docs/safety.md) | What HECS writes, when it puts it back, what happens when things go wrong |
| [Troubleshooting](docs/troubleshooting.md) | Messages and what to do |
| [Questions](docs/faq.md) | Short answers |
| [Other energy managers](docs/other-energy-managers.md) | What each one's public guide says it does |
| [Privacy](docs/privacy.md) | What is stored and every address HECS can contact |

## Helping

Tell me what went wrong and how to make it happen again, using made-up figures. Keep diagnostics,
bills, screenshots of live systems and installation details out of public issues.
[CONTRIBUTING.md](CONTRIBUTING.md) has the development instructions.

For a private review, open **HECS → Help and diagnostics → Prepare support report** as an
administrator. Check the preview and download the JSON file. It includes recent decisions, warning
locations and meter history. It also holds the hours ahead: expected use, sun, prices and battery
level. Keep it off public issue trackers. Only its `battery_test` part is meant for a public page.
[How to read the report](docs/troubleshooting.md#report-a-problem)

The most useful thing you can send is a battery test from a real inverter. If HECS works on yours,
tell me, and it goes on the list. A star on GitHub helps other Home Assistant users find it.

## Licence

**HECS is free for noncommercial use.** The
[PolyForm Noncommercial License 1.0.0](LICENSE) is the only public licence
the HECS author now offers for their work in every version from **v1.0.0 onward**.

The author withdraws earlier public offers on other terms and revokes prior
permissions under those terms to the fullest extent permitted by law.
See [NOTICE](NOTICE) for the full statement.

- **Using HECS at home?** You can install it, change it and share your changes
  under PolyForm.
- **Sharing code?** Under PolyForm, pass on the licence text or its URL and
  every required attribution line in [NOTICE](NOTICE).
- **Selling a product or service?** If your licence doesn't cover the intended
  use, [ask for written permission](https://github.com/araspa/ewma-hecs/issues/new?title=HECS%20permission%20request)
  before proceeding. Leave private details out of public issues.

## AI and code reuse

Please get written permission before training, fine-tuning or evaluating an AI model on HECS, adding
it to a dataset, or using an AI assistant to copy its code into another project. That is a
request about reusing my work, not about how you write yours. HECS is built with the
same tools. You're welcome to use an assistant to understand HECS, set it up or help fix a bug.

The [AI policy](AI_POLICY.md) has the details and how to reach me, and there is a
[machine-readable copy](AI_POLICY.json). These requests cover every version from v1.0.0, are voluntary,
and leave the licence terms unchanged.

HECS comes without warranty. You are responsible for what it controls. The project is independent of
the companies named here. Product names belong to their owners.

## The maths and physics

EWMA is how HECS learns and the plan is how it decides. Underneath both are sums you can check with
a calculator. kW is power, how fast energy moves. kWh is energy, how much.

**An average that leans to today.** Each new reading moves the learned figure by a share of the gap,
called alpha, so older days count for less and less. For your use in each hour of the day alpha is
1/7. At that rate a day loses half its say after about four and a half more days, and a whole month
ago hardly counts. The first few readings count as a plain average, within a limit on each step.

```
new figure = old figure + alpha x (reading - old figure)
```

**Unknown is not zero.** HECS assumes power changes evenly between two readings, and a gap over 180
seconds adds nothing. A missing meter is not counted as 0. The exception is a solar sensor that
sleeps at night: that one reads as 0.

**What your house used.** With no usable house meter, HECS works it out from what goes in and out.
Losses the meters do not see are counted as house use.

```
house kW = solar + bought + battery out - sold - battery in
```

Before it learns your habits, HECS takes off the cars it can start or time and the appliances it
controls, but not air conditioning. Always-on use (fridge, router, standby) is judged from 1 am to 5
am, unless you choose other hours. HECS takes each night's second lowest hour, then the middle value
of the last 7 nights.

**The battery.** The round trip is how much you get back of what you put in. It is 90% unless you
set another, or a measured one is confirmed. HECS assumes half the loss happens each way, so each
way keeps about 95%. The battery stops at your reserve and stays within its own kW. If HECS has
measured that charging slows near full, it counts that too. You can set a wear price for each kWh
taken out.

```
one-way = square root of round trip
energy after (kWh) = energy before + kWh fed in x one-way - kWh given out / one-way
```

**A car on spare sun.** Spare sun is turned into whole amps, the size of the current. A car cannot
charge below its lowest current, 6 A unless you change it. When the sun then gives less, the rest
comes from the grid or the battery until charging stops. Tell HECS your main breaker limit: with
none it assumes 100 kW. The limit in HECS is a convenience, not protection.

```
charger kW = amps x volts x phases / 1000
```

**Sun.** HECS compares each forecast with what your panels really made, then corrects it. What the
panels did in the last half hour also adjusts the next 8 hours. When HECS works from a sunlight
forecast, it allows for heat as well: panels make less as they get hotter, and wind cools them.

```
panel temperature C = air temperature C + 0.03125 x sunlight (W/m2) x (1 - 0.025 x wind (m/s))
```

Sun that the house, the battery and your export limit cannot take is counted as lost. So is sun held
back while the price for selling is below zero, if you let HECS stop selling then.

**Heat.** A closed house drifts towards the temperature outside, quickly at first and then more
slowly as the two get closer. Expected house use adds cooling above 24 °C outside and heating below
16 °C outside, learned from your own days. A simple model also says how fast the whole house warms
or cools with the air conditioning off. In it, k is how leaky the house is, g is how much the sun
warms it, and sun runs from 0 (none) to 1 (full).

```
degrees per hour = k x (outside C - inside C) + g x sun (0 to 1)
```

**Money.** Energy is priced at the price in force when you bought or sold it. The daily charge
counts every day from the first reading to the last. A demand charge is a fee on your highest
half-hour average of bought power in set hours. HECS shows it apart from the energy bill, and
measures it only in half hours. All of this is an estimate: your retailer's bill is the one that
counts.

```
estimated energy bill = bought kWh x buy price - sold kWh x sell price + daily charge x days
demand charge = rate per kW per day x highest kW x days in the month
```

**The plan.** HECS plans in half hours, or in the shorter steps of a live price if you choose that,
usually 36 hours ahead. It makes the plan again every 5 minutes and acts only on the first step. In
each step it can use, hold or charge the battery. It sells from the battery only if you switch that
on, and it does only what your inverter can do. It works backwards from the end, because what a full
battery is worth now depends on what the later hours will cost. Working back through 41 battery
levels finds the lowest likely cost without trying every possible day. Each step is judged against
three days: one with less sun and more use than forecast, one as forecast, and one that is better.

```
cost = kWh bought x buy price - kWh sold x sell price + kWh from battery x wear price
```

It also counts penalties, such as for passing the breaker limit or missing a charge level you asked
for, and the value of the energy left at the end. To save money, it buys for the battery when the
later price covers the losses, the wear and a margin of about 1 cent (0.01 of your currency) per
kWh. A charge level, a storm reserve or a demand charge can make it buy as well.

```
round trip x (later price - wear) > price now + margin
```

HECS can also replay past weeks as a simulation. The replay knows the real sun and use in advance,
which a real plan never does. So its figure is an upper limit. It is not a saving on your bill and
not a promise.

[Maths and physics](docs/maths-and-physics.md) goes further. It says why each sum has the shape it
has, works an example for each, and says what each one leaves out.
