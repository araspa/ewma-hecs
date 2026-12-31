# Cars and chargers

HECS can manage a charger when Home Assistant can verify the vehicle, cable and
charging state and can send direct start and stop commands. Start in Watch only
and confirm the readings for each vehicle.

> **Tested status.** The notes below come from the documents and source code of each
> integration. They have not been confirmed on hardware with this version. If yours works, or
> does not, please open an issue and say what you picked.

If a running HECS charge loses trustworthy power readings, HECS asks the
charger to stop only when it can still confirm the same home session. Check
the charger, power units and number of phases. Confirm that charging stopped
at the charger. Let Home Assistant see the car unplugged at home before
reconnecting it. A power fault blocks automatic restarts across reloads.

## Add a car

Open **Settings > Devices & services > EWMA + HECS** and press the button to add a car. Give it
a name and pick its devices: the charger, the car, or both. HECS then suggests the entities.
Check each one.

| What it asks for | Needed? | Why |
| --- | --- | --- |
| **Name** | Yes | Shown on the dashboard and in messages |
| **Charging switch** | Yes, or use actions | For control, also confirm location and plug state |
| **Actions to start** and **Actions to stop** | Instead of the switch | For chargers that need an action, not a switch |
| **Plugged in** | Required for control | Confirm the cable at the vehicle. A yes/no sensor or the charger's status text both work. Words such as Preparing, Paused, Finishing and Completed count as plugged in. |
| **Charging current** | Recommended | A number in amps that HECS can change. This is what makes solar charging smooth. |
| **Charging power** | Recommended alongside the plug sensor | Confirms delivery and separates car use from household demand. A meter that reports something else, such as amps, reads unknown and **Health** names it. Without a power sensor, HECS estimates power from charging status and current, and before it starts it needs a reliable reading of the charging status or of the on/off switch. An unknown or restored switch alone is not enough. The history HECS reads on first start cannot show what a car without this sensor took, so that charging is learned as house use at first. |
| **Charge level of the car** | Recommended | So HECS knows how much the car needs. Without it, HECS asks for a third of the target, about 27 % of the battery at the usual 80 %. |
| **Where the car is** | Required for control | Use the vehicle tracker or a separate binary sensor that identifies this car at home. |
| **Wake button** | Optional | Pressed if the car does not answer the first time |
| **Voltage**, **Phases**, **Lowest current** and **Highest current** | Yes | To turn amps into kilowatts. Defaults are 230 V, 1 phase, 6 to 32 A. Set the highest to what your wiring allows. |
| **Supply phase for single-phase charging** | Optional | Choose L1, L2 or L3 only if the line is fixed and verified. Leave unknown for three-phase charging or a variable connection. |
| **Battery size of the car** | Yes | To know how long a charge takes. Default 60 kWh. With a charging power sensor, HECS measures it afterwards. |
| **Let the home battery charge this car** | Optional, off at first | See [below](#from-the-home-battery) |

Without a switch or both actions, HECS cannot directly start or stop the car.
A compatible vehicle timer can still accept bookings in **Ready by a set time** mode.

The charger and the car often come from two integrations. That is fine: take the switch and
amps from the charger, and the battery level and location from the car. Two devices saved with
the same switch are not controlled until each has its own. **Health** names them, and HECS stops
its own charge there or asks you to check.

### More settings for a car

These are on the car's settings page too. Each one is optional.

| Setting | Meaning |
| --- | --- |
| **Fill from the grid up to** | Bought power stops at this level. Spare sun carries on to the target. Leave it at 100 % to use one limit. On the dashboard it is the **Grid limit** number. |
| **Start on spare sun when it covers** | At 100 % the car waits until spare sun can run it alone. At 50 % it starts when the sun covers half of its lowest charge speed and the grid gives the rest. |
| **Be ready for when it usually leaves** | Off at first. HECS learns when the car leaves on each day of the week and aims to finish 15 minutes earlier. Until it knows a day, it uses the ready-by time. See [how it learns](how-it-learns.md#when-the-car-leaves). |
| **The car's own charge limit** | For a car that stops itself at its own limit. While the car is plugged in at home and HECS looks after it, HECS raises that limit to your target, and can restore your value when unplugged at home. Restoration waits for a confirmed home location before sending any command. |
| **The car's timer: start** and **end** | For a car that cannot be started and stopped from Home Assistant. Choose both timer fields or neither. In **Ready by a set time** mode HECS writes the first continuous booking only while the car is at home, plugged in and idle. |

**Last charge** shows the last session: how much came from the sun, the battery and the grid,
what it cost, and the price per kWh.

## Phase monitoring

A three-phase service can supply a car that draws on just one phase. Set
**Phases** to the number the **car actually uses** with this charger.
For an adjustable charger at 230 V and 6 A, the nominal starting power is
230 × 6 ÷ 1,000 = **1.38 kW** on one line, or **4.14 kW** on three balanced
lines. This assumes near-unity power factor and voltage from line to neutral.
With only an on/off control, HECS has to budget the configured full current.
For a car with no charger controls the minimum is a reference based on your
settings. Check that the actual charger can start at this current.
Use measured real power for actual delivery. Do not multiply a meter's
total kW reading by the phase count again.

1. Open **Settings > Devices & services > EWMA + HECS > Configure > Phase monitoring**.
   Check suggested sensors against the grid meter. Suggestions need one
   identifiable grid meter and enabled, readable channels on that device.
2. For each line you want to see, select its current in A or mA. The bars use
   magnitude. Optionally add voltage in V and signed real power in W or kW.
   Choose positive import and negative export. Avoid cumulative energy in kWh,
   apparent power, separate import-only readings and duplicate entities.
3. Enter a current limit only if a verified value applies to every monitored
   line. Otherwise leave it blank. It is a chart reference, unless you turn on
   the [phase limit](#phase-limit). HECS cannot protect wiring or switch a
   charger between phases.
4. Save and open **Cars** or **Energy > Devices**. The busiest label compares
   the monitored currents. A tie or missing current removes the label. Signed
   powers can cancel in the grid total even while individual currents are high.
   Clear all the phase fields to remove the monitor.

### Phase limit

**Not yet tested in a real three-phase home.** It is off until you turn it on.
This is not a safety device. The breaker is.

When a phase carries more than you allow, HECS lowers the charge current of a car
on that phase, and lets it go up again when there is room. It is one more upper
bound on the current the car would get anyway. It never raises a car above its
plan, never switches another load and never touches a charge that somebody else
started. A car in **Charge now** counts as run by HECS, also if the charge was
already going.

To set it up, on the **Phase monitoring** page:

1. Select the current sensor of every phase your cars use.
2. Enter the current limit for each line, such as the rating of the main breaker.
3. Enter the safety margin, or leave it blank for 3 A. HECS aims for the limit
   less the margin.
4. Turn on **Lower the car when a phase is over the limit**.

For each car, set **Phases** and, for a car on one phase, the supply phase. When
the supply phase is not known, HECS counts all three, so the busiest phase sets
the bound.

**How long it waits.** The further a phase is above the target, the sooner HECS
acts:

| Above the target | HECS acts |
| --- | --- |
| By more than a quarter | At the next update, about 30 seconds |
| By more than a tenth | After 5 minutes |
| By any amount | After 7 minutes |

A full kettle takes about four minutes, so most short peaks pass without a
change. These times are a choice about comfort. They follow no standard and say
nothing about what your wiring or breaker can take. After a change, HECS waits
for a newer reading before it lowers again.

**The way back.** HECS wants five minutes with room to spare, then adds 2 A at a
time, at most once a minute. A paused car starts again at its lowest current. It
needs 2 A of room more than the step, so it does not swing up and down.

**Lowest current.** When there is not room for the charger's lowest current, the
car is paused. A charger that only switches on and off is paused or left on.

**Two cars.** The car that comes last in your order gives way first. Room that is
given to one car is not given to the next.

**When a reading is missing.** A current that has not been reported for two
minutes, or is not in A or mA, is not used and not guessed. After one more minute
a car on that phase is held at its lowest current. A paused car stays paused and
a charger that only switches on and off is not started. **Health** says so.

**When the power meters are lost** HECS can still lower a car that is charging,
but it cannot pause it. It keeps it at its lowest current and says so.

**Watch only and Control off.** HECS sends nothing. **Health** says what the
phase limit would do with a car that is charging.

**What it does not cover.** A car in **Off** mode, a car that charges on its own
timer, a charge HECS did not start, and every other load. What HECS has held back
is not saved over a restart. A car that takes less than its set current can stay
held longer than it needs to.

### When will a car show a line?

Leave the supply phase unknown unless you have verified it. For single-phase
charging, HECS suggests a line after at least three qualifying starts, and only
when the last five of them, or all there are, point to the same line. It needs all three currents, all three signed powers and
a separate home charging meter. The car must be home with a confirmed cable
and power reading during the charge. A steady idle period establishes the
baseline. Charging must start at 1 kW or more and hold steady for at least
90 seconds. Just one line must rise by roughly the measured car power.
Gaps, conflicting starts, overlapping charges and battery or appliance changes
can delay a suggestion. The result is an estimate. Check it independently.

### What the charging numbers mean

- **Requested** is a HECS current request when it controls an adjustable
  charger. **At home** is metered delivery. Watch only makes no request.
- **Typical** uses a weighted average of measured power in the current
  charge-level range. It takes three stable measurement windows of at least
  one minute each. A changing rate can hide the estimate. A current setting
  is never treated as measured current.
- A **suggested pause** can appear after repeated short runs. It does not
  delay charging. Advice and line suggestions do not change the control plan.
- Readings older than two minutes drop out. A meter that reports only changes
  may need a regular update interval. The [support report](troubleshooting.md#prepare-a-support-file)
  includes numerical phase data when configured. Treat it as private.

## Check the car before enabling control

Every vehicle needs its own location and plug signals. A phone, a household
presence sensor or another car cannot identify the vehicle at the cable. Check the
settings again if two cars use the same charger. HECS disables ambiguous mappings
until they are resolved. A direct charger switch is the simplest control. Custom
actions must be direct service calls. Delays and nested scripts cannot be safely
cancelled after a departure.

**Cars** shows where the car is, the cable state, and who is managing a charge.
A fresh report of arrival cannot validate old charging data. HECS waits for
consistent readings after arrival and rejects implausible power. When these
checks fail, inspect the car status and the last reports from the charger before
changing any setting. HECS does not treat a missing reading as zero energy.

- **Current limits.** With a current control, HECS rounds down to a supported
  setting and checks the reported value before starting. If its minimum exceeds the available power,
  HECS waits. It waits for charging to stop before restoring the earlier current. If the charger
  refuses a higher current, HECS asks five times, a minute apart, and then every ten minutes. It
  gives your own current back, also after a pulled cable, a restart or a failed try.
- **Manual charging.** **Spare sun only**, **Spare sun and cheap power** and
  **Ready by a set time** leave an outside session alone. **Charge now** is an explicit request. A manual timer edit pauses timer management.
  Choose another mode, then **Ready by a set time** again, when you want HECS to resume.
- **Split bookings.** A single timer uses only the first continuous block.
  Two timer fields cannot be changed atomically. A partial update can require
  manual inspection if permission or location is lost between writes.
- **Loss of location.** HECS sends no command while the car is away or unverified.
  For up to two minutes it can recognise a continuing session after a brief gap. The same two
  minutes cover a plug sensor that stops reporting. If the car is at home and you pull the cable
  out, HECS turns off the charger switch it turned on, so the next car does not start by itself.
  If the session cannot be tied to the original request, check the charger
  directly. A local charger deadline can still operate while Home Assistant
  is offline.

## Charging modes

Each car gets its own **Charging mode**, **Charge up to** and **Ready by**.

| Mode | What it does |
| --- | --- |
| **Off** | HECS leaves this car alone |
| **Spare sun only** | Uses spare solar by default. Partial grid support and battery top-ups are separate choices. |
| **Spare sun and cheap power** | Uses cheap power and spare sun. The optional evening top-up can use the home battery outside cheap periods. |
| **Ready by a set time** | Books low-cost hours to aim for the ready-by target and takes spare sun on the way. It may buy at night although the next day is sunny: **Spare sun only** uses sun only unless you allow more. |
| **Charge now** | Starts at the fastest supported rate that fits within the site limit, regardless of price |

A new car starts in **Spare sun only** mode with a target of 80 %.

### Charge now for a time or an amount

Each car HECS can start has **Charge now for**, under **Charge now** on the **Cars** page. Pick
1, 2, 3, 4 or 6 hours, or 10, 20, 30 or 40 kWh. The car starts at once, under the same rules as
**Charge now**, including the site limit. Pick **Off** to end it early. The
[`hecs.charge_car`](automations.md#hecscharge_car) action takes other amounts, and the list then
shows **Another amount**.

- **Hours** are clock time from the moment you ask. Two hours asked at 19:40 end at 21:40, even
  if the site limit paused the car in between. The status says **until 21:40**.
- **Energy** is what the car's charging power sensor measured. A time with no reading adds
  nothing, so the charge may run a little past the amount. If the sensor stops reading, the
  amount is never reached and the charge goes on to **Charge up to**. A car with no power sensor
  has no energy choices. The status says how much is left.

It also ends when the car reaches **Charge up to**, when the car takes no power for ten minutes
while told to charge, when it is unplugged or leaves home, on **Back to automatic**, when you
choose a charging mode, and when Control is turned off. Pressing **Charge now** removes the end.

At the end the car goes back to the mode it had before. HECS stops the charge at once unless that
mode wants it to go on, for example because there is enough spare sun.

A restart keeps the end time and the energy counted so far. If the end time passed while Home
Assistant was off, the charge ends as soon as HECS can read the car. HECS stops the charger only
if it can still tell that the charge is its own. After more than half an hour off it may not be
able to. HECS then leaves the charger alone and sends a notification to check the car.

### How solar charging behaves

- It starts when there has been enough spare sun for the car's lowest amps for a minute and a
  half. On one phase at 230 V with 6 A, that is about 1.5 kW. On three phases it is three times
  as much.
- It can increase current as the sun strengthens and reduce it sooner if the site limit requires it.
- It rides through clouds. It stops after about five minutes without enough sun, sooner if it is
  far short, and waits ten minutes before it starts again. If clouds stop it twice within an
  hour, it waits twenty minutes.
- If your charger cannot change its amps, HECS waits for enough sun to cover full speed. Set
  **Highest current** to a lower number if you want it to start earlier, and set the charger to
  the same number.

### The home battery and the car

The usual order is the home battery, then the cars.

- Below 80 % the home battery keeps all the spare sun it can use, and the car waits.
- From 80 % to 95 % the battery hands the sun over bit by bit. The car starts at low amps and
  speeds up as the battery fills. The battery keeps filling all the while.
- From 95 % the car may have all of it.
- If there is easily enough sun left today to fill the battery, the handover starts at 30 %
  instead of 80 %.
- A battery that cannot take all the sun (it is nearly full, or its charge power is small)
  never holds the car back. What the battery cannot use goes to the car within a minute.

All of this can be changed, and a car can go ahead of the home battery. See
[Who gets the spare sun](wizard.md#who-gets-the-spare-sun). The **Spare sun now** sensor shows
the order in use and how much the battery is handing over.

### Evening battery top-up

Open **Cars** and turn on **Evening battery top-up** for a vehicle. Only one car takes a
top-up at a time. This
optional rule runs from 15:00 to 23:00 local time in **Spare sun only** or
**Spare sun and cheap power** mode, outside cheap periods. It checks the next departure and whether the household
can get through the night and refill from solar tomorrow. It uses the same
reserve, weather, tariff and charger checks as the morning option. It can
start earlier in the evening when enough energy is available.

Neither top-up runs while nobody is home, while **Sell from the battery** is on, while another
car at home is charging, or while the house buys more than 0.05 kW from the grid.

The two timed options start off. A Watch-only preview cannot enable either
option when you later switch to Control. The separate setting below permits
battery use outside those times. Leave it off to restrict transfers to the
selected windows.

## From the home battery

Some evenings the home battery holds more than the house will use before the sun is back. With
**Let the home battery charge this car** on, a car in **Spare sun only** mode may take that energy.

- At most 3 kW, and one car at a time. A car that is already charging keeps its place. After
  that, the emptiest car goes first.
- Only energy the plan never touches before the battery is full again, less 2 kWh and the learned
  safety margin (at least 5 % of the battery). If the plan does not see the battery filling again, nothing is given.
- Not while power is cheap, and not while the battery is being held or charged.
- If the house starts to buy from the grid, the car slows down and then stops.

The car's status then reads *Charging from the home battery, which holds more than the house
needs*. Every kWh loses a little on the way through two batteries, so this is for energy that
would otherwise sit there, not a way to save money every night.

### The real size of the car's battery

The size you typed is often the one on the brochure. HECS measures the real one: on every charge
that lifts the level by 15 points or more, it divides the energy that went in by the points
gained. After three such charges that agree with each other, it uses its own number. The car's status sensor shows
`battery_kwh` and whether it is `battery_measured`. This needs the charging power sensor. Without one the size you typed stays in use.

### Does the car's power sensor tell the truth?

HECS compares a steady charge with the house reading before it started.
After six qualifying starts, the car status shows `house_meters_see` in percent.
Below 50% or above 180% gives a **Health** message. A delay, another load or a
meter boundary can affect the result. The comparison cannot calibrate a meter.
Version 2.1.10 started this count afresh.
See [troubleshooting](troubleshooting.md).

### Manners

- Automatic modes leave manual charges alone. **Charge now** asks HECS to take over.
- If the car stops by itself twice, HECS leaves it alone until you plug it in again, change its
  mode or ask for a charge.
- When the house is close to its breaker limit, the car slows down first.
- After a confirmed stop, HECS can restore the previous current if its setting is still unchanged.

If you chose a [grid outage sensor](safety.md#grid-outage-sensor), HECS stops a charge it started
while the grid is off, and every start waits, also **Charge now**. A charge you started yourself is
left alone. A charge you asked for in kWh goes on when the grid is back. One you asked for in hours
keeps its end time, so the outage uses up part of it.

### If the car does not start

HECS tries three times, about a minute and a half apart, and presses the wake button from the
second try. Then it shows *The car did not start charging when asked* and sends an alert if you
chose that one.

## Notes for each brand

| Charger or car | What to pick |
| --- | --- |
| **Tesla** (Tessie, Tesla Fleet, Teslemetry) | Switch *Charge*, number *Charge current*, button *Wake*, and the car's battery level, location and charging sensors. Set the car's own *Charge limit* at or above your HECS target. |
| **Tesla over Bluetooth** | A local Bluetooth proxy can give you the same controls without the cloud |
| **Tesla Wall Connector** (built in) | Read only. Use it for power and cable status on a dedicated charger, with vehicle location and controls from the car. |
| **OCPP chargers** (OCPP, HACS) | The charge control switch and the *Maximum current* number. Or use actions with `ocpp.set_charge_rate`. |
| **Easee** (HACS) | Use actions, see below |
| **Zappi** (myenergi, HACS) | Zappi has its own solar modes. Use one or the other. For HECS, use actions, see below. |
| **Wallbox** (built in) | Switch *Pause/resume* and number *Maximum charging current* |
| **go-e** (HACS) | The charging current number, and actions that set the force state |
| **OpenEVSE** (built in) | Number for the charge rate, the select *Override state* and the switch *Manual override* |
| **KEBA** (built in) | Use actions: `keba.set_current`, `keba.enable`, `keba.disable` |
| **Ohme** (built in) | Ohme plans charging by itself. Check for schedule conflicts before using charge-mode actions. |
| **BYD cars** | The community *BYD Vehicle* integration from HACS gives the battery level and whether the car is charging. For control, also provide a vehicle-specific home signal and separate plug status. |
| **A plain smart plug or relay** | The switch, and the power sensor if it has one. It must be rated for hours at full load. |
| **Others** (Kia, Hyundai, Ford, Volkswagen, BMW and so on) | Often good for battery level and location. For starting and stopping, the charger is usually more reliable than the car's cloud. |

## Custom actions

Use actions when a switch is not enough. Give both a start and a stop list. HECS gives you:

| Value | Meaning |
| --- | --- |
| `{{ amps }}` | The charge current HECS wants |
| `{{ power_w }}` | The same in watts |
| `{{ reason }}` | Why, in words |

The **start actions run again every time the amps change**, so they must be safe to repeat.
Without a separate current control, pass `{{ amps }}` or `{{ power_w }}` directly
to the charging limit. HECS budgets the full configured power for a fixed action.
A custom action can request a limit without proving the charger applied it.
Confirm the measured draw before relying on an action.

### Easee

Start:

```yaml
- action: easee.set_charger_dynamic_limit
  data:
    device_id: YOUR_CHARGER_DEVICE
    current: "{{ amps }}"
- action: easee.action_command
  data:
    device_id: YOUR_CHARGER_DEVICE
    action_command: resume
```

Stop:

```yaml
- action: easee.action_command
  data:
    device_id: YOUR_CHARGER_DEVICE
    action_command: pause
```

### Zappi

Zappi does not take a current in amps. It takes a mode, so HECS can only switch it on and off.

Start:

```yaml
- action: select.select_option
  target:
    entity_id: select.zappi_charge_mode
  data:
    option: Fast
```

Stop:

```yaml
- action: select.select_option
  target:
    entity_id: select.zappi_charge_mode
  data:
    option: Stopped
```

HECS assumes that a charger with start actions follows the amps you give it. Because a Zappi in
*Fast* mode does not, set **Lowest current** and **Highest current** to the same number, the speed it
really charges at.

### KEBA

Start:

```yaml
- action: keba.set_current
  data:
    current: "{{ amps }}"
- action: keba.enable
```

Stop:

```yaml
- action: keba.disable
```

### OCPP

Start:

```yaml
- action: ocpp.set_charge_rate
  data:
    limit_amps: "{{ amps }}"
- action: switch.turn_on
  target:
    entity_id: switch.charger_charge_control
```

Stop:

```yaml
- action: switch.turn_off
  target:
    entity_id: switch.charger_charge_control
```

Names differ between versions. Pick each action in the editor and it shows you the fields yours
has.

## More than one car

Give each vehicle its own tracker, plug status and charging controls. HECS
shares the available power across eligible cars. If two cars share a charger,
do not assign the same switch or current control to both. Use vehicle-specific
controls that identify the connected car unambiguously. If you cannot tell
which vehicle would receive a command, keep automatic control off.

## Check other schedules

Choose one scheduler for routine charging. Check the vehicle and charger apps
for conflicting windows. Keep independent safety limits and protective cutoffs
in place. A timer already stored in a car can run while Home Assistant is offline.

## Top up before morning solar

Open **Cars**, select **Spare sun only** for the car and turn on **Top up before morning solar**.
The switch starts off for every car. Watch only previews the decision without starting
the charger. Enabling a preview never grants control when you leave Watch only.
The separate **Let the home battery charge this car** setting allows a broader
transfer outside the overnight policy. For overnight top-ups alone, leave both the broader setting and the evening switch off.

From 22:00 until 05:00 local time HECS checks whether the coming daylight can
refill the home battery after supplying the household and scheduled loads. The
earlier of 05:00 and the next departure sets the deadline. HECS works back from
that deadline using the car's remaining need, usable battery energy and rate
limits. It keeps the protected reserve, learning margin and an additional energy
buffer. It checks a lower solar and higher demand scenario before offering the transfer.
This option is for fixed tariffs with no export payment. It waits during demand
pricing, personal battery goals, storm reserves and grid or export overrides.
A grid recharge in the plan cannot count as a solar refill.

The top-up requires a current plan, a plugged-in car confirmed at home, a current
charge level and a compatible solar and battery system. Only one car may take the
top-up at a time. A charge started elsewhere stays with its owner. A new
household load, shortfall, grid import, safety override or poor forecast can
cancel the transfer. There is no scheduled purchase to finish a missed top-up.
Use the separate ready-by mode if a departure charge is essential.

## When location is uncertain

If you are upgrading a car you added earlier, set **Where the car is** and **Plugged in**
to different sources in the integration's car settings. A person, a phone or the cable
alone cannot establish that this vehicle is parked at home. A vehicle tracker
must report `home`, or a dedicated at-home binary sensor must report `on`.
Reports older than 15 minutes, restored values and missing states do not qualify.

The **Home charging power** sensor uses the car meter only while the vehicle
is confirmed at home. The Cars page uses this sensor for power history. It may
take a few hours to fill the chart after an upgrade. Previously saved custom
cards pointing directly to the vehicle meter still show that meter.

Without confirmation HECS excludes the car from home charging calculations.
It sends no start, current change, wake, timer, charge limit or remote stop,
including retries. This applies to **Charge now** too. A charger or an automation
already running independently can continue. Do not rely on leaving a zone to
stop a charge. Recheck the vehicle in any external script before a delayed action.
