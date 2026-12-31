# Safety

HECS can move kilowatts. Please read this page before you turn on **Control**.

## The short version

- It starts in **learning mode**. Nothing is controlled until you turn on **Control**. Selling
  battery power is a separate switch and is off too.
- **Watch only**, under *Your house*, keeps **Control** locked off for good. Use it when another
  program runs the battery. When you turn it on, HECS hands back, once, anything it started
  itself: the battery goes back to self-use and a car or load HECS switched on is switched off.
  After that it sends nothing at all. If the battery still charges from the grid or sells after
  that, **Health** says so, and you set the inverter to self-use in its own app. Only an order that
  did not reach the inverter is tried again.
- It uses the integration you already have. It cannot change wiring, limits or protection.
- It only does four things to a battery: self-use, hold, charge and, if you allow it, sell.
- When in doubt it hands the battery back to the inverter.
- **Test the battery control** checks, in about ten minutes, that the inverter does what HECS
  asks. Run it before you turn on **Control**.
- If something else starts steering the battery, HECS steps aside and only watches.
- It is free software with no warranty. You are responsible for your own equipment.

## Keep the real protection in place

HECS saves money. It is not a safety device. These jobs belong to hardware:

| Job | Who does it |
| --- | --- |
| Stop a wire from getting too hot | The breaker, sized by an electrician |
| Keep the battery inside its limits | The battery's own management system |
| Stop the house drawing too much | The breaker, and the charger's own load balancing |
| Keep hot water hot enough | The tank's thermostat |
| Stop a pump that runs dry | The pump's protection |

Never use HECS for anything that people's lives depend on, such as medical equipment.

The [phase limit](chargers.md#phase-limit) can lower a car when one phase is busy. It is off until
you turn it on and has not been tested in a real three-phase home. It acts after seconds or
minutes, depends on your sensors and on Home Assistant, and only reaches a car that HECS charges.
It is not a safety device. The breaker is.

## What HECS does to be careful

**Before it moves anything**

- **Control** is off after you install it.
- Selling from the battery is off until you allow it. Check your contract and your battery's
  warranty first.
- The reserve can never be lower than 5 %.
- You set the highest charge power, export power and import power, and the plan stays inside them.
- People in Home Assistant's read-only group cannot use the HECS actions that change things, such
  as starting a battery charge.

**While it runs**

- It believes the meter, not the order. If the battery does not do what was asked, it asks again
  every minute. After five tries in all it tells you, and from then on it tries every ten minutes.
  With **Control** off it tries to end its own charge or sale for about an hour at most. It stops
  sooner when the battery is back to normal, or the inverter shows another mode. An order that did
  not reach the inverter is tried until it does.
- The end of a hold often does not show on the meter. HECS then trusts an order that raised no
  error. If the battery stays idle after a hold while the house buys power, set it to self-use in
  the maker's own app.
- If Home Assistant restarts before HECS has seen the battery go back to normal, and it still
  charges from the grid or sells, HECS sends that order again, also with **Control** off. This can
  end a charge you started by hand in the meantime. In **Watch only** it sends an order again only
  if the first one did not reach the inverter.
- It waits at least five minutes between changes, so the battery is not pushed back and forth. Going
  back to normal, ending a forced charge or sale, and charging with less power never wait.
- It changes only what it set itself. If you or another app put the battery in a special mode, HECS
  does not claim it. Once HECS has given an order it repeats it every ten minutes, so a change that
  you make by hand in the inverter's app is undone. Use the buttons in HECS, or turn **Control** off
  first.
- A switch that a person turned on is not turned off by HECS. If a person turns off
  something that HECS started, it stays off for the day.
- Pumps and compressors have a shortest run and a shortest rest.
- If a pump or other load does not switch off, HECS asks five times, a minute apart, and then every
  ten minutes.
- **Smoke and gas alarms.** If you chose alarm sensors in **Your house**, HECS does not start the
  air conditioning while one is on, and stops the air conditioning it started at once, without
  waiting for the shortest run. It does the same while the power meters cannot be read. It does not stop a unit that a person
  started. A sensor counts as sounding in any state other than *off*. A sensor that is
  unavailable or unknown blocks nothing, so a detector with a flat battery is not covered. This
  is a courtesy. It is not a fire system, and it does not replace one.
- **The home battery feeds a car only if you said so**, for each car. Then it gives at most 3 kW
  to one car at a time, only energy that the plan does not touch before the sun has filled the
  battery again, and it keeps 2 kWh and the learned safety margin back. It stops when the house
  starts to buy, when power is cheap anyway, or when the battery is being held or charged.
- **A reading has to be fresh.** An outdoor temperature that has not been reported for six hours
  is not used. The forecast takes its place and **Health** says so.

**When something goes wrong**

| What happens | What HECS does |
| --- | --- |
| The grid, solar or battery level cannot be read | After five minutes it gives the battery back to the inverter and stops the cars and loads it started. A car on **Charge now** whose own readings still work, and a load on **Run now**, carry on |
| A power meter has not reported for 15 minutes | Counts as missing |
| An indoor temperature has not been reported for one hour | Counts as missing |
| A battery level or temperature has not reported for six hours | **Health** says which one. HECS does not sell from the battery on an old battery level |
| A power meter, the battery level or the outside temperature shows one number for hours, and something else shows that it had to change | **Health** says which one looks stuck. This is a warning only and changes nothing else |
| The live price is out of date | Does not act on it, and **Health** says so |
| No new forecast | Keeps the last one, tells you after six hours |
| The export limit sensor gives no usable reading and you typed no fixed export limit | Does not sell from the battery, and **Repairs** says why |
| The inverter cannot be reached when HECS has to give the battery back | Remembers it, also over a restart. It tries five times, a minute apart, and then every ten minutes |
| You turn **Control** off | Gives the battery back, and stops the cars and loads it started, also the ones you started with **Run now** |
| HECS itself has a fault or gets stuck | After about five minutes it gives the battery back and stops the cars and loads it started. **Charge now** and **Run now** carry on, as above |
| Home Assistant is shut down or HECS is reloaded | Gives the battery back first. Cars and loads keep running, and HECS finishes them when it is back. **Charge battery now** ends, and HECS leaves a notification that says so. If Home Assistant was off for more than about half an hour, or the car, its cable, current or level changed meanwhile, HECS leaves a running charge alone |
| You disable or delete HECS | Gives the battery back, stops the cars and loads it started, and puts back the charge limits, temperatures and charger currents it changed. If one cannot be put back, a note names it |
| You delete a car or load, or give it another switch | Stops what HECS started there, and puts a raised temperature back. This also happens at the next start when you did it while HECS was not running; for a car only while it is at home and the charge is surely the one HECS started. A car that is away, or a charge that somebody else started since, is left alone. If the device does not answer, a note asks you to check it. In **Watch only** HECS sends nothing at the next start and only shows the note |
| The inverter does not answer while HECS is closing | Tries three times, then leaves you a notification |
| Home Assistant **crashes** or loses power | It cannot give it back. See below. |

## The one thing to check: a crash

If Home Assistant loses power while the battery is charging from the grid, nobody is left to say
stop. What happens next depends on your inverter:

- Some brands forget the order by themselves after a while.
- Others **keep the last order** until something changes it.

When Home Assistant comes back, HECS picks up where it was and puts things right, including
your inverter's own limits after a hold. If it stays off
for a day, look at the battery in the maker's own app. [Inverters](inverters.md) says which
brands have a time limit of their own.

A small battery backup for the Home Assistant computer and the router is a good idea in any case.

## Turning it on for the first time

1. Leave it in learning mode for a few days. Read the **Plan and reason** sentence now
   and then. Does it make sense? The **Mode** sensor says *Ready for control* after 7 learned days
   and 3 days of watching, with nothing wrong. That is advice. You decide.
2. Check that the battery meter goes the right way: charging must show as charging.
3. Pick a moment when you are at home, after dark, and press **Test the battery control**.
4. When **Battery control test** says *Passed*, press **Try control for 24 hours**, or turn on
   **Control** yourself.

If the test fails, leave **Control** off and see [Troubleshooting](troubleshooting.md).

## The battery test

**Test the battery control** asks the inverter to hold, then to charge, then to sell. Selling is only tested if you allow selling and the battery level has reported in the last six hours. Before each step the battery rests at normal for about 30
seconds, so the inverter sees hold, normal, charge, normal, and so on. Each step asks for at most
1 kW and lasts two minutes, or up to about half a minute longer when the battery only starts to
answer at the end. A step passes when the battery meter shows the change on at least two
readings. After the last step the battery always goes back to normal.

- **Stop the battery test** ends it at once, and the battery goes back to normal.
- A restart in the middle ends the test, and the battery goes back to normal.
- If the meters drop out, the test ends at once and the battery goes back to normal.
- The result is on **Battery control test**: *Passed*, *Failed* or *Could not be judged*. Its
  attributes say how each step went, in plain words.
- The sun can hide the result. While the sun is running the house or charging the battery, the
  test says so and asks you to try again after dark.
- A full battery cannot test charging, and a low battery cannot test selling.
- In **Watch only** the test is refused. HECS says: "HECS is set to watch only, so it does not
  test the battery." Turn **Watch only** off first.
- With no inverter set up there is nothing to test, and HECS says so.

If **Control** is on and the battery control has never passed a test, **Health** says "The
battery control has not been tested. Press Test the battery control."

**After an update.** A house that had **Control** on before the test existed is not stopped. HECS
leaves one notification instead: "HECS was updated while it had control. Its battery control has
not been tested yet. Run a battery test when it suits you." It is information, not a fault. This
note has not been checked on a real house yet.

**After you change the inverter or battery settings.** A passed test proves the settings it ran
on: the inverter, its connection, its controls, and the battery meters and how they are read.
Change any of these and the old pass no longer counts: **Battery control test** shows "Not
tested yet". With control on, HECS also leaves one notification: "The inverter or battery
settings changed after the battery test passed. Run the battery test again, so HECS knows the
battery still does what it asks." Control keeps working; **Health** reminds you until the new
test passes. In Watch only, or with control off, nothing asks: the reminder comes when you turn
control on. A pass from a version before 2.0.0 counts for the settings you have when you
update.

## Try control for 24 hours

**Try control for 24 hours** runs the battery test first if it has not passed. When the test
passes, **Control** is turned on for one day. **Trial of control ends** shows when. At the end HECS
sends a notification that counts the orders it gave and the ones the battery did not follow, and
**Control** goes off again. You then decide whether to turn it on for good.

- **End the trial now** ends it early, and **Control** goes off.
- Turning **Control** off by hand ends the trial. Turning it on by hand keeps it on.
- A trial is refused with no inverter, in **Watch only**, with **Control** already on, or while
  another trial is running.

## When something else steers the battery

HECS steps aside when it sees the battery being steered by something it did not ask. That is
one of these:

- For ten minutes the battery charges from the grid, or sells to it, steadily at more than 1 kW,
  and HECS did not ask for it.
- Three of HECS's orders are ignored in one day.

**Stepped aside** then turns on and **Health** says: "Something else was steering the battery, so
HECS is only watching for a day, then it tries again. Press Take control back to start sooner."
HECS sends one order to give the battery back to the inverter, and then nothing until the day is
over. If that order does not reach the inverter, HECS tries again, every minute
at first and then every ten minutes. After three tries it tells you.

Press **Take control back** when you know why it happened and want HECS in charge. HECS then
believes you for a week, even if the readings look odd again. Take control back is kept over a
restart.

Another program, a power company or a change in the inverter's own app can all cause this. See
[Run one optimiser](#run-one-optimiser).

## Storm watch

If you chose **Weather warnings** or a **Forecast for strong wind** under **Your house**, HECS
watches them for storms. When it finds one, **Storm watch** turns on and the battery is filled
to **Storm reserve** and kept there, so you have power if the grid goes down.

- It reads the words of each warning, whole words only. Thunderstorms, cyclones, hail,
  damaging or destructive winds, gales, tornadoes, blizzards and severe weather count. "No
  thunderstorms expected" does not. Flood, fire and marine warnings do not count.
- A weather entity that says lightning, hail or exceptional weather right now counts too.
- From the forecast, it counts gusts of 90 km/h or more, thunderstorms or hail in the next
  36 hours. It asks for the forecast every 30 minutes.
- Storms come in bands, so the watch waits an hour after the last sign before it lets go.
- A warning that ends for one district only still counts, because it may go on where you live. It stops counting when its text says that the whole warning is over.
- If the source cannot be read, the last storm it told of still counts, for up to 12 hours. Then
  the usual hour runs.
- HECS fetches nothing. It reads only what Home Assistant already holds.
- In **Watch only**, or with **Control** off, the watch turns on but HECS sends nothing to the
  battery.
- HECS sends the message *Storm watch on* when the watch starts. If **Control** was off, it says
  it once more when **Control** comes on and keeps the reserve. A restart while the watch is on
  does not send it again.

The watch cannot know about a storm that your warning source does not report. It is a help, not
a promise of backup power.

## Grid outage sensor

Some inverters and battery systems have a sensor that shows whether the grid is on. You can give
HECS that sensor under **Your house**, in **Is the grid on**. Then say which state means the grid
is off. Sensors differ. Some say `on` while the grid is fine, others say `on` while the house runs
off the grid. Both fields are empty until you fill them in.

While the sensor says the grid is off:

- HECS starts no car and no appliance, books no time for them, and **Charge now** waits.
- It stops a car charge that it started itself.
- An appliance that HECS started finishes its shortest run and then stops.
- A run you asked for keeps its end time. A long outage can use all of it up.
- A charge or an appliance that somebody else started is left alone.
- HECS does not raise a car's own charge limit. A limit or a set temperature that it had raised
  goes back to yours.
- The status of each car and appliance, and the home page, say **Waiting: the grid is off**.

Off counts at once. On counts again after the sensor has said so for 5 minutes. A sensor that
gives no answer is neither off nor on, so nothing changes. After 15 minutes without an answer,
**Health** says so. An outage is remembered over a restart.

This is not backup protection. HECS does not manage the backup of your inverter, and the outage is
not part of the plan. The orders to the home battery stay as they are. A car timer that HECS has
already written stays in the car. HECS has no rule of its own for pool frost or for hot water
hygiene, so keep those protections in the equipment itself.

## Negative prices

If you chose the **Setting that limits selling** under **Your house** and turned on **Stop selling
when the price to sell is below zero**, HECS stops the house from selling while the selling price
is below zero.

1. When the selling price has been below zero for a minute, HECS sets the export limit to 0.
2. It then checks for two minutes that selling has stopped: three quiet readings, under 0.15 kW.
3. If selling did not stop, it puts your value back and **Health** says so.
4. When selling has paid again for a minute, it puts your own value back.

**Selling stopped** is on while the limit is held at 0. Its *note* attribute says why.

- A change you make to the limit by hand is left alone. HECS does not fight it. There are two
  exceptions:
  - A value of 5 % or less of your own value: HECS takes it for its own 0 and puts your value back
    when selling pays again.
  - Your own old value: HECS takes it for a limit that did not hold. It sets 0 again, up to three
    times. Then it leaves your value, **Health** says so, and it does not try again that day. To
    sell sooner, turn off **Stop selling when the price to sell is below zero**.
- Your own value is kept over a restart, and put back after one.
- If you pick another setting, HECS first puts your value back in the old one.
- If the price has been unknown for 15 minutes, your value goes back.
- Some inverters cannot go all the way to 0. A value of 5 % or less of your own value counts as
  stopped.
- It needs **Control** on, and does nothing in **Watch only**, while HECS has stepped aside, or
  during a battery test.
- While HECS can stop the selling, the plan counts a price below zero as 0. With **Control** off,
  in **Watch only**, or if the limit did not stop the selling, the plan counts the real price.

HECS never starts or goes on with a planned sale from the battery while the live price to sell is
below zero. The battery runs the house until the price is zero or more. This needs no setting. A
battery test you start still tries a short sale.

[Inverters](inverters.md#export-limits) lists the inverters that can do this.

## Stop everything

Turn off **Control**. The battery goes back to the inverter, and HECS stops the cars and loads that
it started.

To be completely sure, put the inverter in self-use in its own app, and disable HECS under
**Settings > Devices & services**.

## Run one optimiser

Two programs that steer the same battery will fight. Before you turn on **Control**, turn off
the control part of every other energy manager, any battery control in an EV charging program,
the inverter maker's AI mode and your own automations that steer the battery. The programs can
stay on in read-only mode if you want to compare.

A virtual power plant, or any contract in which the power company controls your battery, also
counts. Check with them first.

## Found something unsafe?

Please do not open a public issue. [SECURITY.md](../SECURITY.md) says how to report it.
