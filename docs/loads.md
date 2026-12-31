# Pool pumps, hot water, air conditioning and other loads

A load is something that has to run for a while but not at a fixed time, such as a pool pump or
hot water. HECS can move it to spare sun or cheap hours.

## Add one

Open **Settings > Devices & services > EWMA + HECS** and press the button to add a load. Give it a
name and say what it is: pool pump, hot water, air conditioning or something else.

| Question | Notes |
| --- | --- |
| **What to switch** (optional) | A switch, or a helper. Lights, fans and water heaters work too. For air conditioning, a climate entity is best. Leave it empty if you only have an energy meter. |
| **Power it uses** | What it uses when it runs, in kW. On the label or from a smart plug. |
| **Power sensor** (optional) | If it has one. Then HECS knows what it really uses. You need this, the switch, or both. |
| **Needed every day** | How many minutes it must run each day. 0 means only when power is free. |
| **Not before** and **Not after** | The hours it may run. The same time twice means all day. |
| **Shortest run** and **shortest rest** | Protects motors and compressors from being switched on and off all the time |
| **Finished** (optional) | A yes/no sensor that says there is nothing left to do, such as *water is hot* |

Two devices saved with the same switch are not controlled until each has its own. **Health**
names them.

What the form suggests:

| | Power it uses | Needed every day (minutes) | Shortest run | Shortest rest |
| --- | --- | --- | --- | --- |
| Pool pump | 1 kW | 240 | 30 min | 10 min |
| Hot water | 3 kW | 120 | 15 min | 10 min |
| Air conditioning | 2 kW | | 20 min | 10 min |
| Something else | 1 kW | 0 | 15 min | 10 min |

## Modes

| Mode | What it does |
| --- | --- |
| **Off** | HECS leaves it alone |
| **Spare sun only** | Runs on sun that would otherwise be sold |
| **Spare sun and cheap power** | Runs on spare sun, and when power is cheap |
| **Enough every day, at the best time** | Takes spare sun, and books the rest of its daily minutes in the cheapest hours |

A new load starts in **Spare sun only** mode.

**Run now** runs it straight away, whatever the price: for its daily minutes, or an hour if it has
none. **Control** must be on. A restart keeps the request.

### Good manners

- It starts when spare sun has covered all of its power for two minutes, and rides through a cloud
  for about five.
- If you switch it off by hand while HECS runs it, it stays off for the rest of the day.
- HECS cannot see who switched it off while Home Assistant was down. A load that HECS was running
  and that is off after a restart or a power cut also stays off for the rest of the day. Press
  **Run now** or **Back to automatic** to let it run again.
- If you switch it on by hand, HECS does not switch it off.
- The switch has to show that it is on within two minutes. If it is slower, HECS takes it as
  switched on by hand and leaves it on.
- If it does not switch off, HECS asks five times, a minute apart, and then every ten minutes.
- It waits its turn. The usual order is the home battery, then cars, then loads. You can change
  it: see [Who gets the spare sun](wizard.md#who-gets-the-spare-sun).
- **On a demand charge**, a load HECS started is paused while a half hour in the demand window is
  close to the month's highest. Its **Status** says *Paused: this half hour is close to the
  month's highest*. Air conditioning, a load you started with **Run now** and a load you
  switched on or off by hand are never touched. See
  [Demand charges](power-plans.md#demand-charges).

If you chose a [grid outage sensor](safety.md#grid-outage-sensor), nothing starts while the grid
is off, and what HECS started stops after its shortest run.

### Extra heat on spare sun

A hot water system or a thermostat can store more sun if it is set a little hotter while the sun
is spare. On the HECS integration page, choose **Change spare sun load** for the load and set
**Extra heat on spare sun**, for example 5 °C. While HECS runs the load on spare sun, it raises the set temperature by that much. When the
sun is gone it puts your own setting back.

- It needs a `water_heater` or `climate` entity as the switch. A plain switch has no temperature
  to set.
- Air conditioning gets extra heat only while it heats, never while it cools.
- Hot water is never set above 75 °C, nor above the highest value the entity allows.
- A setting you change by hand wins. HECS puts back your value after a restart too.
- 0 turns it off. It needs **Control** on, and does nothing in **Watch only**.

## Only an energy meter

A power meter is enough to monitor a load without a controllable switch.

Add the load, leave **What to switch** empty and pick the **power sensor**. HECS then:

- knows when it runs, from the meter, and counts its minutes today
- keeps it in what it learns about the house, because it cannot move it
- says in its **Status** when it is a good time: *There is enough spare solar
  power to run it now*, *Power is cheap now* or *Off. No spare sun or cheap power right now*.
  Outside the hours you set, once its finished sensor is on, or for hot water and air conditioning
  while the house is **Away**, it says that instead
- for air conditioning, gives the same [advice](physics.md#the-advice) as for a unit it can
  drive: *Worth switching on now*, with the reason

There is no mode and no **Run now** button for it, because HECS cannot switch it. You do that, by
hand or on its own timer. A notification when the status changes is a three-line automation.

Put a smart switch or a relay on it later, choose **Change spare sun load** for the load on the
integration page, pick the switch, and HECS can run it for you.

## A home that keeps its own automations

Do your own automations already run the hot water, the car or other loads? You can keep them, and
let HECS show and learn. Choose one of these:

- Turn on **Watch only** under *Your house*. HECS then
  [sends nothing at all](how-it-learns.md#watch-only-monitoring-mode).
- Let HECS control the battery only. Set up the inverter, tell HECS about your cars and loads as
  below, and turn on **Control**. Your own automations must then leave the battery alone: two
  programs that steer the same battery
  [will fight](safety.md#when-something-else-steers-the-battery).

Tell HECS about each device that has its own power meter:

- **A load.** Pick its **Power sensor** and leave **What to switch** empty.
- **A car.** Pick **Charging power**, **Plugged in** and **Where the car is**. Leave **Charging
  switch**, both lists of actions and both timer fields empty. Without **Plugged in** and **Where
  the car is**, HECS takes it that the car charges at home.

What HECS does with these devices:

- It never switches them, in **Watch only** or with **Control** on.
- It leaves what they use out of [**Always-on use**](how-it-learns.md#always-on-use).
- It keeps what they use in the expected use of the house, by hour of the day, so the plan counts
  on it.
- For a car with a **Charging power** sensor, it looks at the price of each finished charge.
  **Top saving** can then tell you that the car charges at dear times.

HECS learns when such a device runs, not why. If your own automation runs a load on spare sun
only, HECS expects that load at its usual hours on a dull day too. The plan can then keep or buy
more energy for the battery than that day needs.

A device you do not tell HECS about counts as use of the house. If it runs at night, it raises
**Always-on use**.

## Pool pump

Pools need a certain number of hours a day, more in summer. Set the minutes to what your pool
needs and choose **Enough every day, at the best time**. On a sunny day it all runs on spare
sun. On a grey day the cheapest hours do the job.

If your pool runs its own timer as well, turn that off, or HECS will think a person did it.

For a salt chlorinator, set the shortest run to what its maker recommends.

**Pool water temperature.** Warm water needs more filtering than cold. If you have a water
temperature sensor, pick it as **Pool water temperature** and set the daily minutes for a pool at
24 °C. HECS then scales them:

| Water | Share of your minutes |
| --- | --- |
| 10 °C or colder | Half |
| 16 °C | Three quarters |
| 24 °C | All |
| 27 °C | One and a half times |
| 30 °C or warmer | Twice |

Between those it goes in a straight line. A reading counts only after the pump has run for five
minutes, so the probe sees pool water and not the water standing in the pipe. The result is
rounded to five minutes and never more than 23 hours.

## Hot water

> **Safety first.** Stored hot water must get hot enough, often enough, to stop Legionella. Follow
> your local rules: 60 °C is the usual number. Leave the tank's own thermostat and safety valves
> alone. HECS decides when the power is on and, with extra heat, may raise the set temperature
> for a while. It does not guarantee that the tank gets hot.

- The switch must be able to carry the load. A 3.6 kW element needs a proper contactor or a relay
  made for it, put in by an electrician. A small smart plug can catch fire.
- Set the daily minutes to what a cold tank needs. The tank's thermostat stops it earlier.
- If you have a tank temperature sensor, make a *done* sensor from it, such as *above 60 °C*.
- In **Spare sun only** mode there is no promise: after three grey days you may have a cold
  shower. Use **Enough every day, at the best time** to be sure of the minutes.
- A solar diverter (a box that sends spare sun to the element in small steps) does this job by
  itself. Do not use both.

When the house is set to **Away**, HECS does not heat water.

## Air conditioning

For air conditioning HECS asks for comfort limits instead of minutes:

| Question | Suggested | Meaning |
| --- | --- | --- |
| **Cool down to** | 22 °C | How cool to make it when it runs early |
| **Too hot** | 26 °C | Where you stop being comfortable |
| **Warm up to** | 21 °C | How warm to make it when it runs early |
| **Too cold** | 18 °C | Where you stop being comfortable |

Two more settings are empty at first, and nothing changes while they are. Both need a climate
control.

| Question | Meaning |
| --- | --- |
| **Temperature when people are home** | Used instead of *Cool down to* while somebody is home. It must be below *Too hot* and no lower than *Too cold*. HECS keeps to the unit's own lowest, highest and step. |
| **Fan speed when people are home** | Asked on a second page, if the unit offers fan speeds. HECS sends it once at each start while somebody is home, so you can change it. |

Who is home comes from the **Who is home** entity, and the house set to **Away** counts as nobody.
Without that entity, or when it cannot be read, HECS takes it that people are home. If somebody
comes home while HECS runs the air conditioner, HECS sets your temperature and fan speed once. If
everyone leaves and it keeps running, HECS sets *Cool down to* again. An air conditioner you
started yourself is left as you set it.

The wider the gap between *cool down to* and *too hot*, the more heat the house can store, and the
more you can save.

| Mode | What it does with the advice |
| --- | --- |
| **Off** | Shows the advice and does nothing |
| **Spare sun only** | Runs on spare sun when the house can use it |
| **Spare sun and cheap power** | Also runs ahead of time, but only while power is cheap |
| **Enough every day, at the best time** | Also runs ahead of time whenever that beats running later |

[House physics](physics.md) explains the advice.

- **Pick an indoor temperature sensor** in **Your house** first. Without one, or
  without a weather forecast, HECS cannot tell whether cooling or heating is needed, and does not
  start it in any mode.
- With a climate entity HECS sets cooling or heating and the temperature. With a plain switch it
  can only switch it on and off, so the unit must already be set to the right mode.
- HECS does not run it when the house is **Away**, or when the *who is home* entity says that
  nobody is.
- **Run in an empty house on spare sun** changes the second half of that. With it on, the unit
  may still run when nobody is home, to have the house ready, but only on sun that would be sold
  and only once the battery is full. It never buys power or uses the battery for an empty house.
- While a **smoke or gas alarm** you chose is on, HECS does not start it and stops what it
  started. See [safety](safety.md).
- HECS never switches off air conditioning that a person turned on.
- Air conditioning you use yourself at night, or because it is hot right now, is yours to control.

## Other ideas

- **A dehumidifier** in **Spare sun only** mode, with its *tank full* sensor as the done sensor
- **A heated towel rail**: 60 minutes, **Enough every day, at the best time**, from 04:00 to 07:00
- **Underfloor heating in a slab**: **Spare sun and cheap power** mode overnight
- **An e-bike or tool charger** on a smart plug in **Spare sun only** mode

## What should not go here

- Fridges and freezers
- Medical equipment
- Anything that must not start by itself, or must not stop half way
- **Dishwashers, washing machines and dryers.** Cutting their power half way is a bad idea. Add
  them as an *appliance* to see what each run costs, and ask HECS for
  [the best time to start](automations.md#when-should-i-start-the-dishwasher).
