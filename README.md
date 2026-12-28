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
  <strong>Where is the power going? Would another battery plan cost less?</strong><br>
  Simulated example · <a href="#read-the-dashboard">See the dashboard gallery</a>
</p>

You charge your battery overnight while power is cheap. By sunrise it's full.
At midday your panels are producing more than you can use, and you're selling
that surplus for less than you paid to fill the battery.

Tomorrow could be cloudy. That same overnight charge could help you avoid
buying power at the evening peak.

**How much should you buy tonight?**

HECS looks at your electricity prices, solar forecast and daily routines. Every
five minutes it updates a plan, usually for the next 36 hours, coordinating your battery,
EV charging, hot water, pool pump and air conditioning. You choose what gets
priority. The dashboard explains each decision in plain English.

## What makes HECS V2 different?

- **It can be tried before it is trusted.** Watch only writes down the battery plan HECS would have
  used, then compares its estimated cost with what your meter says you paid. If your present
  system is cheaper, it shows that. The comparison pauses on demand-charge plans.
- **One order for the whole home.** You decide who gets spare sun first: the battery, each car, hot
  water, the pool pump or the air conditioning.
- **Made for Australian bills.** Pick a published plan, choose one of the three Synergy plans in
  Perth, or type your prices. Then see whether another plan would have cost less with your own use.
- **It says why.** The battery, each car and each load carry a reason in plain English.
- **It does not guess at a missing reading.** A gap is shown as unknown and left out of the totals,
  not counted as zero.
- **It gives the battery back.** Shut down Home Assistant normally, or disable or delete HECS, and it
  returns the battery to the inverter. If that fails, it tries again and tells you. A power cut or a
  crash gives it no chance to.
- **AI has to earn its place.** It is off at first. When on, it starts by only comparing, and its
  estimated fees are counted.
- **It all happens in Home Assistant's own screens.** No settings file, add-on, extra server or HECS
  account.

### Beside other energy managers

There are other good projects. This is what their public guides said on 26 December 2026. "Not
found" means we did not find it there; it may still exist. We compared guides, not results: nobody
has run them all in the same house.

| | HECS | Predbat | EMHASS | HAEO | evcc | GridIQ |
| --- | --- | --- | --- | --- | --- | --- |
| **Set-up** | Home Assistant screens | Add-on or Docker, with a settings file and web screens | Add-on, Docker or Python | Home Assistant screens | Add-on or own server, with web screens | Home Assistant screens |
| **Watch without control** | Yes, and compares the plan's cost with your meter | Read-only mode | Advises; your automations act | Advises; your automations act | Suggestions only, if you choose; experimental, and needs sponsorship or your own server | For cars and heat pumps; not found for the battery |
| **What it plans** | Battery, cars, pool pump, air conditioning; hot water on spare sun or by daily minutes | Battery, cars, a hot water diverter | Battery, cars, hot water, pool, heat pumps | Battery, cars, loads that can wait | Battery and cars; heaters and sockets on spare sun or cheap power | Battery, cars, hot water, heat pumps |
| **Learns from your home** | Use, solar error, slow charging near full, room heat | Use, solar error, battery curves | Use, solar error | Use, through its companion HAFO | Use, heating, solar (experimental) | Use, solar error, battery, house heat |
| **Compares power plans on your own use** | Plans you add; three Synergy plans built in for Perth | Plans you add | Not found | Not found | Not found | UK tariffs only |
| **Storm reserve from weather warnings** | From warning sensors you choose | Yes, from a European feed you switch on | Not found | Reserve for outages, not from warnings | Not found | Not found |
| **Demand charges** | Priced in the plan; the battery covers whole half hours or none | Not found | Yes, priced in the plan | Not yet | Power limits; price not found | Not found |
| **Licence** | [Free for non-commercial use](#licence) | Free for personal use | MIT | MIT | MIT; some parts need sponsorship | Apache-2.0 |

**Where another project may suit you better:** Predbat and evcc have been used by many more homes.
evcc speaks to hundreds of chargers and meters. EMHASS and HAEO work out the lowest-cost plan with
a mathematical solver. HAEO handles several batteries in
any wiring. GridIQ models heat pumps in more detail. No HECS inverter link is confirmed on a real
inverter yet. [See what has been tested](docs/inverters.md#what-has-been-tested-on-real-equipment).

## Compare before handing over control

**Already using an energy manager? Keep it running.**

Choose **Watch only** during setup. HECS leaves control with your existing system
and records the battery decisions it would make using the forecasts available at
the time.

Open **Costs** and find **Metered vs modelled** on the HECS Energy dashboard. For each matched
five-minute interval, HECS compares your measured energy cost with the estimated
cost of its battery plan. It accounts for energy left in the battery and any
wear cost you set.

**If your current setup comes out cheaper, you'll see that too.**

The comparison holds actual EV and appliance use fixed. It pauses on demand-charge
plans. Check the matched hours and gaps before drawing conclusions. These are
[simulated estimates](docs/field-comparison.md), and actual bill savings can vary.

**[Install HECS](#install-in-three-steps). Let it learn. Compare the results. Then decide.**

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
  <strong>Power now, by day and by night.</strong> Follow the change from solar export to battery and grid supply.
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
[Use the compact controls](docs/dashboard.md#the-control-card) ·
[Compare the layouts](dev/screen-review/progress.md)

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

## What HECS does through the day

### One plan for the whole home

If your battery and EV charger each try to use the same 3 kW of spare solar,
you could end up buying power from the grid. HECS shares that power in the order
you choose. Set a departure time for the car, keep a battery reserve for the
evening and let flexible loads use the solar that's left.

### A plan that learns from yesterday

HECS learns how demand changes through the week and checks its solar forecasts
against what your panels produced. It measures how charging slows near full and
can [calibrate battery capacity and efficiency](docs/battery-calibration.md)
once it has enough reliable observations. [Optional peak protection](docs/energy-model.md#optional-peak-protection)
checks what happened on recent high-use evenings. Before cheap power ends,
HECS also checks what happens if the sun falls short. The plan shows the
battery target, the projected level and any gap.

### Cool the room before prices rise

If a room holds its temperature well, it may cost less to cool it on midday
solar before electricity prices rise. HECS learns how quickly indoor
temperatures change. Its [room forecasts](docs/room-forecasts.md) show how well
each prediction performs against a simple guess that the temperature will stay
the same.

### Your energy. Your data. Your control.

HECS runs inside Home Assistant. There's no HECS account, subscription, separate
server or mandatory AI service. HECS sends no telemetry to the project.
[Privacy](docs/privacy.md) explains what optional services receive.

It's **free for personal, non-commercial use** under the [project licence](#licence).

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

It is probably **not** for you if you have one flat price, no solar and no battery. There is
nothing to move to a better time.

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
   instead, except in the Northern Territory (see [Find my plan](#save-money)). In parts of
   regional Western Australia another company sells the power: type the prices from your bill.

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

The [automated checks](https://github.com/araspa/ewma-hecs/actions/workflows/ci.yml)
cover the planner, service responses, settings and safety rules. The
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

## Compared with a fixed timer

| Decision | Fixed timer | HECS V2 |
| --- | --- | --- |
| How much electricity to buy tonight | The same charging window every night | Adjusts the plan as solar, usage and price forecasts change |
| Who gets the spare solar | Each device follows its own schedule | Shares available power according to your priorities |
| When to charge the EV | Starts at a set time | Can schedule cheaper slots around a departure target |
| What to do when export prices turn negative | Follows the schedule | Can limit exports on supported inverters and restore the previous limit afterwards |
| How to check the result | Compare meter readings by hand | Compare measured costs with simulated battery decisions over matched intervals |

## What you get

### Save money

- **A 36-hour plan, every five minutes.** It buys only what the sun will not cover, as late in
  the cheap window as is safe, so a sunny surprise can still do it for free.
- **It knows your week.** It learns your use for each of the seven days, not just workdays and
  weekends. Public holidays run like a Sunday.
- **It learns how far to trust the sun forecast.** It keeps a careful figure that the real sun beats on
  about four days in five, and plans on more or less sun as that figure moves.
- **A battery goal by a time.** "At least 80% by 17:00, every day", or once for a single day.
  If the goal is out of reach, it says how close it will get.
- **Negative prices.** Choose the **Setting that limits selling** and turn on **Stop selling when
  the price to sell is below zero**. With **Control** on, HECS then sets your inverter's export
  limit to zero when selling costs money, checks for two minutes that the selling really stopped,
  and puts your own value back when the price recovers. The house and battery still use all the sun.
- **Demand charges.** If your network charges for your highest half hour in a window, HECS
  keeps buying low in that window, uses the battery to cover whole half hours of it, and
  pauses cars on cheap or spare-sun charging, and flexible loads, when a half hour is heading
  for a new high.
- **Find my plan (Australia).** In the set-up, choose **Find my plan in the published plans
  (Australia)**. Pick your retailer, type your postcode and choose your plan from
  the published plan data. The form comes back filled in for you to check. Your postcode stays
  on your device: HECS downloads the retailer's whole list and filters it at home.
- **Find my plan in Western Australia.** On Perth time you get three Synergy plans to pick from,
  with their prices filled in. HECS compares them on your own use once it has recorded every hour
  of one day, from midnight to midnight. The **Cheapest power plan** sensor and the **Costs** tab
  show the result. If your power comes from another company, as in parts of regional Western
  Australia, type your own prices. See [the Synergy plans](docs/power-plans.md#western-australia-synergy).
- **A stale price is not acted on.** If a live price feed stops updating, HECS plans on your
  normal rates and says so. It will not react to a "negative" or "spike" price that is hours
  old.


### Protect the battery and the house

- **Self-test before control.** Proves on your own meters that the battery holds, charges and
  sells when asked, then puts it back to normal. A restart in the middle still puts it back.
- **Steps aside when something else steers.** If an automation, the inverter's own schedule or
  a power company's app charges the battery from the grid, or sells from it, for ten minutes, or the battery ignores
  HECS again and again, HECS goes back to watching for 24 hours and tells you why. One button
  takes control back.
- **24-hour trial.** Control for one day, then it lets go by itself and reports.
- **It learns how the battery slows near full.** Most batteries take less power as they fill.
  HECS measures that curve on your battery, so the plan does not count on power the battery
  will refuse, and the car does not wait for a battery that has stopped taking the sun.
- **Storm watch.** Pick the warning sensors from your weather service and, if you like, a
  forecast. When a warning names a storm or the forecast shows strong gusts, HECS keeps the
  storm reserve until an hour after the warning ends.
- **Bad readings are thrown out.** One reading of 60 kW from a 5 kW house, or a battery level
  that drops to 0 for one read, does not swing a plan or teach HECS something false.
- **A dead source is named.** A meter that has not reported for 15 minutes counts as unknown,
  and HECS tells you which one. It never takes silence to mean everything is fine.
- **If it cannot see, it lets go.** The battery goes back to the inverter's own self-use mode.
- **It keeps your reserve** and knows your main breaker. Car and battery charging stay under the
  limit you give it.


### Cars

[See the charging history and controls](docs/images/cars.png) · [Phase monitoring](docs/chargers.md#phase-monitoring)

Give each car its own **Where the car is** and **Plugged in** sensors.
HECS needs fresh confirmation of both before starting a charge. If the vehicle
is away or its location is uncertain, HECS sends no commands, even a stop.
Check both readings in **Watch only** before enabling control.

Choose a mode on the car's tile or use **All cars** to set a shared mode.

| Mode | What it means |
| --- | --- |
| **Spare sun only** | Uses spare solar by default. You can separately allow partial grid support or battery top-ups. |
| **Spare sun and cheap power** | Spare sun all day, plus the cheapest hours on your plan, up to the grid limit you set. |
| **Ready by a set time** | HECS books low-cost hours to aim for your departure target. |
| **Charge now** | Requests charging regardless of price. You can give it an end, in hours or kWh. Home, plug, charger and site limits still apply. |
| **Off** | HECS leaves the car alone. |

- **A Cars page built for you.** One page with every car, its mode, its target as a slider, a
  12-hour graph of its level and power, and who gets the spare sun first. With two or more cars,
  **All cars** buttons set every car to one mode at once. Charge now asks before it starts.
- **Optional battery top-ups.** In **Cars**, turn on **Top up before morning solar**
  or **Evening battery top-up** for each eligible car. Both start off. HECS checks
  the household reserve and the forecast solar refill before offering energy.
  [See the time windows and conditions](docs/chargers.md#evening-battery-top-up).
- **Charge now for a time or an amount.** Pick 2 hours or 20 kWh, and the car goes back to its
  usual mode afterwards. An amount needs the car's charging power sensor.
- **Manual sessions.** Automatic modes leave a charge you started alone. Charge now
  explicitly asks HECS to manage it.
- **Two limits per car.** Fill from the grid up to one level, and from the sun up to a higher
  one. Cheap power gets you to 60%, free sun takes it to 90%.
- **Start on part sun.** Let a car start when the sun covers, say, half of its lowest charge
  speed, with the grid giving the rest.
- **Ready for when you usually leave.** HECS learns the time each car usually leaves in the
  morning on each day of the week and can plan for an earlier finish.
- **The car's own charge limit.** If the car stops itself at its own limit, HECS can raise it
  while the car is plugged in at home. Restoring the earlier setting requires confirmed
  home location and an unchanged limit.
- **Cars that charge on their own timer.** For a car Home Assistant cannot start or stop, HECS
  can write the first continuous booking into its timer. Manual timer edits pause scheduling.
- **A level that does not freeze.** When a car stops reporting its level while it charges,
  HECS carries the level on from the energy that went in, and marks it as estimated.
- **Each charge split three ways.** How much came from the sun, the battery and the grid, and
  what a kWh in the car really cost.
- **Shared power budget.** HECS accounts for pending starts when planning car, battery
  and appliance loads. Keep the charger's own electrical protections in place.

### Spare sun and loads

![How spare sun is shared out](docs/images/spare-sun.svg)

- **You choose who gets the spare sun.** The usual order: the home battery first, then a gentle
  handover to the cars as the battery nears full, then everything else. Put your house in a
  different order under [Who gets the spare sun](docs/wizard.md#who-gets-the-spare-sun).
- **Hot water on spare sun.** While the tank runs on spare sun, HECS can raise its set
  temperature by an amount you choose (10 °C, for example), up to 75 °C, and put your setting
  back after. The tank stores the sun as heat.
- **Pool hours by water temperature.** With a water temperature sensor, the pump runs longer
  in warm weather and shorter in cold, between half and twice your daily time.
- **Air-con that cools early on spare sun**, and stops while a smoke or gas alarm you chose is
  on. Pool pumps and air-con with only an energy meter are watched and advised.


### Understand your power

![The plan for the next 36 hours](docs/images/plan.png)

- **What it is doing and why**, in one sentence, all the time.
- **Your top three savings.** Each finding is plain arithmetic on your own meter history, with a
  yearly dollar figure and one thing to do about it. For example: the car charged on dear
  power, sun was sold and bought back the same evening, or the battery sat unused while the
  house bought at peak. No AI guesses here.
- **The always-on load.** What the house draws when nobody is using anything, and what that
  costs over a year. You get at most one alert a week if it rises, because a fridge on its way out or a
  heater left on can show up there first. Air conditioning
  that runs every night counts in this figure too.
- **Sun lost today.** How many kWh of sun will be thrown away today because selling
  is limited or stopped, and when, so you can run something then.
- **What a stored kWh is worth right now**, worked out from the plan ahead.
- **Replay last month on day one.** With a home battery, see what the plan could have saved on
  your own history.
- **A fair test run before you hand over.** In **Watch only**, HECS plays its own live decisions
  against each real day and shows what it would have paid next to what you paid. No hindsight:
  a day the forecast got wrong counts against it.
- **Cost today and this month**, what the solar and battery saved, and what you paid above the
  cheapest price of each day. "Would another plan be cheaper?" answered from your own
  history, for the plans you add and, in Perth, the three Synergy plans.
- **Energy, Cars and a compact control card**, with a standard Home Assistant layout
  available as a fallback. See [the dashboard guide](docs/dashboard.md).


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
- Automatic current limiting by phase. The phase monitor only watches. Car charging
  slows for the import limit of the whole house, not for one phase.
- Languages other than English.
- Proof on a real inverter for each connection. [None is confirmed
  yet](docs/inverters.md#what-has-been-tested-on-real-equipment), which is why the battery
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

## How HECS works

![How HECS works](docs/images/how-it-works.svg)

**EWMA** is how it learns. It stands for *exponentially weighted moving average*: an average
that cares more about last week than last winter. One strange day barely moves it. A new
fridge or someone working from home moves it within a week or two.

**HECS** is how it decides. It stands for *home energy control system*. Every five minutes it
tries the ways the next hours could go (usually 36), half an hour at a time, picks the cheapest one that
keeps the house running, does only the first step, then looks again.

[The maths and physics](#the-maths-and-physics) further down shows the sums behind both. Read
[how it learns](docs/how-it-learns.md) for the forecasting methods.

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

## Documentation

| | |
| --- | --- |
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
| [Energy model](docs/energy-model.md) | Equations, assumptions and validation |
| [Maths and physics](docs/maths-and-physics.md) | Each sum in plain words, with a worked example and what it leaves out |
| [Safety](docs/safety.md) | What HECS writes, when it puts it back, what happens when things go wrong |
| [Troubleshooting](docs/troubleshooting.md) | Messages and what to do |
| [Questions](docs/faq.md) | Short answers |
| [Privacy](docs/privacy.md) | What is stored and every address HECS can contact |

## Helping

For a private review, open **HECS → Help and diagnostics → Prepare support report**
as an administrator. Check the preview and download the JSON file. It includes
recent decisions, warning locations and meter history. It also holds the hours
ahead: expected use, sun, prices and battery level. Keep it off public issue
trackers. Only its `battery_test` part is meant for a public page. [How to read the report](docs/troubleshooting.md#report-a-problem)


If HECS helps you make better use of your energy, star the project on GitHub
to help other Home Assistant users find it.

Describe the behaviour and steps to reproduce it using simulated inputs. Keep
diagnostics, bills, screenshots of live systems and installation details private.
See [CONTRIBUTING.md](CONTRIBUTING.md) for development instructions.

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

**Please get written permission before training, fine-tuning or evaluating an
AI model on HECS, adding it to a dataset or using an AI assistant to copy its
code into another project.** This request covers every version from v1.0.0.

You're welcome to use an assistant to understand HECS, configure it or help fix
a bug. If the ideas inspire your own work, please link back to this project.

The [AI policy](AI_POLICY.md) explains the request and how to contact the author.
There is also a [machine-readable copy](AI_POLICY.json). These requests are
voluntary and leave the licence terms unchanged.

HECS comes without warranty. You are responsible for what it controls.
The project is independent of the companies named here. Product names belong
to their owners.

## The maths and physics

EWMA (an average that favours newer readings) is how HECS learns, and the plan is how it decides.
Underneath both are plain sums. kW is power, how fast energy moves. kWh is energy, how much.

**An average that leans to today.** Each new reading moves the learned figure by a share of the
gap, called alpha, so older days count for less and less. For your use in each hour of the day
alpha is 1/7. The first few readings count as a plain average, within a limit on each step.

```
new figure = old figure + alpha x (reading - old figure)
```

**Unknown is not zero.** HECS assumes power changes evenly between two readings, and a gap over
180 seconds adds nothing. A missing meter is not counted as 0. The exception is a solar sensor
that sleeps at night: that one reads as 0.

**What your house used.** With no usable house meter, HECS works it out from what goes in and out.
Losses the meters do not see are counted as house use.

```
house kW = solar + bought + battery out - sold - battery in
```

Before it learns your habits, HECS takes off the cars it can start or time and the appliances it
controls, but not air conditioning. Always-on use (fridge, router, standby) is judged from 1 am to
5 am, unless you choose other hours. HECS takes each night's second lowest hour, then the middle
value of the last 7 nights.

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
panels did in the last half hour also adjusts the next 8 hours. Sun that the house, the battery
and your export limit cannot take is counted as lost. So is sun held back while the price for
selling is below zero, if you let HECS stop selling then.

**Heat.** Expected house use adds cooling above 24 °C outside and heating below 16 °C outside,
learned from your own days. A simple model also says how fast the whole house warms or cools with
the air conditioning off. In it, k is how leaky the house is, g is how much the sun warms it, and
sun runs from 0 (none) to 1 (full).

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

**The plan.** HECS plans in half hours, or in the shorter steps of a live price if you choose
that, usually 36 hours ahead. It makes the plan again every 5
minutes and acts only on the first step. In each step it can use, hold or charge the battery. It
sells from the battery only if you switch that on, and it does only what your inverter can do. It
works backwards from the end to find the lowest likely cost. It tries a day with less sun and more
use than forecast, one as forecast, and one that is better.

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
which a real plan never does. So its figure is an upper limit. It is not a saving on your bill
and not a promise.

The fuller guide has worked examples and says what each part leaves out:
[Maths and physics](docs/maths-and-physics.md).
