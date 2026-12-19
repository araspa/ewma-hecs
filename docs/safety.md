# Safety

HECS can move kilowatts. Please read this page before you turn on **Control**.

## The short version

- It starts in **learning mode**. Nothing is controlled until you turn on **Control**. Selling
  battery power is a separate switch and is off too.
- **Watch only**, under *Your house*, keeps **Control** locked off for good. Use it when another
  program runs the battery. When you turn it on, HECS hands back, once, anything it started
  itself: the battery goes back to self-use and a car or load HECS switched on is switched off.
  After that it sends nothing at all.
- It uses the integration you already have. It cannot change wiring, limits or protection.
- It only does four things to a battery: self-use, hold, charge and, if you allow it, sell.
- When in doubt it hands the battery back to the inverter.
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

## What HECS does to be careful

**Before it moves anything**

- **Control** is off after you install it.
- Selling from the battery is off until you allow it. Check your contract and your battery's
  warranty first.
- The reserve can never be lower than 5 %.
- You set the highest charge power, export power and import power, and the plan stays inside them.

**While it runs**

- It believes the meter, not the order. If the battery does not do what was asked, it tries again,
  and after five more tries it tells you. From then on it tries every ten minutes.
- It waits at least five minutes between changes, so the battery is not pushed back and forth. Going
  back to normal, ending a forced charge or sale, and charging with less power never wait.
- It changes only what it set itself. If you or another app put the battery in a special mode, HECS
  does not claim it. Once HECS has given an order it repeats it every ten minutes, so a change that
  you make by hand in the inverter's app is undone. Use the buttons in HECS, or turn **Control** off
  first.
- A switch that a person turned on is not turned off by HECS. If a person turns off
  something that HECS started, it stays off for the day.
- Pumps and compressors have a shortest run and a shortest rest.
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
| The grid, solar or battery level cannot be read | After five minutes it gives the battery back to the inverter and stops the cars and loads it started |
| A reading does not change for 15 minutes | Counts as missing |
| No new forecast | Keeps the last one, tells you after six hours |
| You turn **Control** off | Gives the battery back, and stops the cars and loads it started, also the ones you started with **Run now** |
| HECS itself has a fault or gets stuck | After about five minutes it gives the battery back and stops the cars and loads it started |
| Home Assistant is shut down or HECS is reloaded | Gives the battery back first. Cars and loads keep running, and HECS finishes them when it is back |
| You disable or delete HECS | Gives the battery back and stops the cars and loads it started |
| The inverter does not answer while HECS is closing | Tries three times, then leaves you a notification |
| Home Assistant **crashes** or loses power | It cannot give it back. See below. |

## The one thing to check: a crash

If Home Assistant loses power while the battery is charging from the grid, nobody is left to say
stop. What happens next depends on your inverter:

- Some brands forget the order by themselves after a while.
- Others **keep the last order** until something changes it.

When Home Assistant comes back, HECS picks up where it was and puts things right. If it stays off
for a day, look at the battery in the maker's own app. [Inverters](inverters.md) explains how to
test this safely and where each brand has a time limit of its own.

A small battery backup for the Home Assistant computer and the router is a good idea in any case.

## Turning it on for the first time

1. Leave it in learning mode for a few days. Read the **What is happening and why** sentence now
   and then. Does it make sense? The **Mode** sensor says *Ready for control* after 7 learned days
   and 3 days of watching, with nothing wrong. That is advice. You decide.
2. Check that the battery meter goes the right way: charging must show as charging.
3. Pick a moment when you are at home, turn on **Control**, and press **Charge battery now**.
4. Within two minutes the battery should charge. Look at the inverter's own app, not only at HECS.
5. Press **Back to automatic**. The battery should go back to normal at once.

If step 4 or 5 does not work, turn **Control** off and see [Troubleshooting](troubleshooting.md).

## Stop everything

Turn off **Control**. The battery goes back to the inverter, and HECS stops the cars and loads that
it started.

To be completely sure, put the inverter in self-use in its own app, and disable HECS under
**Settings > Devices & services**.

## Run one optimiser

Two programs that steer the same battery will fight. Turn off the control part of Predbat, EMHASS,
evcc's battery control, the inverter maker's AI mode and your own automations before you turn on
**Control**. They can stay on in read-only mode if you want to compare.

A virtual power plant, or any contract in which the power company controls your battery, also
counts. Check with them first.

## Found something unsafe?

Please do not open a public issue. [SECURITY.md](../SECURITY.md) says how to report it.
