# Pool pumps, hot water, air conditioning and other loads

Some things do not care *when* they run, as long as they run. Those are the easiest savings in the
house.

## Add one

Open **Settings > Devices & services > EWMA + HECS** and press the button to add a load. Give it a
name and say what it is: pool pump, hot water, air conditioning or something else.

| Question | Notes |
| --- | --- |
| **What switches it** (optional) | A switch, or a helper. Lights, fans and water heaters work too. For air conditioning, a climate entity is best. Leave it empty if you only have an energy meter. |
| **Power** | What it uses when it runs, in kW. On the label or from a smart plug. |
| **Power sensor** (optional) | If it has one. Then HECS knows what it really uses. You need this, the switch, or both. |
| **Minutes a day** | How long it must run each day. 0 means only when power is free. |
| **From** and **to** | The hours it may run. The same time twice means all day. |
| **Shortest run** and **shortest rest** | Protects motors and compressors from being switched on and off all the time |
| **Done sensor** (optional) | A yes/no sensor that says there is nothing left to do, such as *water is hot* |

What the form suggests:

| | Power | Minutes a day | Shortest run | Shortest rest |
| --- | --- | --- | --- | --- |
| Pool pump | 1 kW | 240 | 30 min | 10 min |
| Hot water | 3 kW | 120 | 15 min | 10 min |
| Air conditioning | 2 kW | | 20 min | 10 min |
| Something else | 1 kW | 0 | 15 min | 10 min |

## Modes

| Mode | What it does |
| --- | --- |
| **Off** | HECS leaves it alone |
| **Solar** | Runs on sun that would otherwise be sold |
| **Cheap** | Runs on spare sun, and when power is cheap |
| **Smart** | Takes spare sun, and books the rest of its daily minutes in the cheapest hours |

A new load starts in **Solar** mode.

**Run now** runs it straight away, whatever the price: for its daily minutes, or an hour if it has
none. **Control** must be on.

### Good manners

- It starts when spare sun has covered all of its power for two minutes, and rides through a cloud
  for about five.
- **If you switch it off by hand while HECS runs it, it stays off for the rest of the day.**
- **If you switch it on by hand, HECS does not switch it off.**
- It waits its turn. The usual order is the home battery, then cars, then loads. You can change
  it: see [Who gets the spare sun](wizard.md#who-gets-the-spare-sun).

## Only an energy meter

This is how my own pool pump and air conditioning are set up. Each has an energy meter and
nothing that Home Assistant can switch.

Add the load, leave **What switches it** empty and pick the **power sensor**. HECS then:

- knows when it runs, from the meter, and counts its minutes today
- keeps it in what it learns about the house, because it cannot move it
- says in its **Status** when it is a good time: *Spare sun can run it for free now*, *Power is
  cheap now* or *Off. No spare sun or cheap power right now*
- for air conditioning, gives the same [advice](physics.md#the-advice) as for a unit it can
  drive: *Worth switching on now*, with the reason

There is no mode and no **Run now** button for it, because HECS cannot switch it. You do that, by
hand or on its own timer. A notification when the status changes is a three-line automation.

Put a smart switch or a relay on it later, open the load under **Configure**, pick the switch, and
HECS can run it for you.

## Pool pump

Pools need a certain number of hours a day, more in summer. Set the minutes to what your pool
needs and choose **Smart**. On a sunny day it all runs on spare sun. On a grey day the cheapest
hours do the job.

If your pool runs its own timer as well, turn that off, or HECS will think a person did it.

For a salt chlorinator, set the shortest run to what its maker recommends.

## Hot water

A tank of hot water is the cheapest battery you can own.

> **Safety first.** Stored hot water must get hot enough, often enough, to stop Legionella. Follow
> your local rules: 60 °C is the usual number. Leave the tank's own thermostat and safety valves
> alone. HECS only decides when the power is on. It does not know the temperature and does not
> guarantee that the tank gets hot.

- The switch must be able to carry the load. A 3.6 kW element needs a proper contactor or a relay
  made for it, put in by an electrician. A small smart plug can catch fire.
- Set the daily minutes to what a cold tank needs. The tank's thermostat stops it earlier.
- If you have a tank temperature sensor, make a *done* sensor from it, such as *above 60 °C*.
- In **Solar** mode there is no promise: after three grey days you may have a cold shower. Use
  **Smart** to be sure of the minutes.
- A solar diverter (a box that sends spare sun to the element in small steps) does this job by
  itself. Do not use both.

When the house is set to **Away**, HECS does not heat water.

## Air conditioning

This one is different. HECS asks for comfort limits instead of minutes:

| Question | Suggested | Meaning |
| --- | --- | --- |
| **Cool to** | 22 °C | How cool to make it when it runs early |
| **Too hot** | 26 °C | Where you stop being comfortable |
| **Heat to** | 21 °C | How warm to make it when it runs early |
| **Too cold** | 18 °C | Where you stop being comfortable |

The wider the gap between *cool to* and *too hot*, the more heat the house can store, and the more
you can save.

| Mode | What it does with the advice |
| --- | --- |
| **Off** | Shows the advice and does nothing |
| **Solar** | Runs on spare sun when the house can use it |
| **Cheap** | Also runs ahead of time, but only while power is cheap |
| **Smart** | Also runs ahead of time whenever that beats running later |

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

- **A dehumidifier** in Solar mode, with its *tank full* sensor as the done sensor
- **A heated towel rail**: 60 minutes, Smart, from 04:00 to 07:00
- **Underfloor heating in a slab**: Cheap mode overnight
- **An e-bike or tool charger** on a smart plug in Solar mode

## What should not go here

- Fridges and freezers
- Medical equipment
- Anything that must not start by itself, or must not stop half way
- **Dishwashers, washing machines and dryers.** Cutting their power half way is a bad idea. Add
  them as an *appliance* to see what each run costs, and ask HECS for
  [the best time to start](automations.md#when-should-i-start-the-dishwasher).
