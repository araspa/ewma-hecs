# Cars and chargers

HECS works with any car or charger that Home Assistant can start and stop. There is no list of
approved models.

> **Tested status.** The notes below come from the documents and source code of each
> integration. They have not been confirmed on hardware with this version. If you get yours
> going, please open an issue and tell us what you picked.

## Add a car

Open **Settings > Devices & services > EWMA + HECS** and press the button to add a car. Give it
a name and pick its devices: the charger, the car, or both. HECS then suggests the entities.
Check each one.

| What it asks for | Needed? | Why |
| --- | --- | --- |
| **Name** | Yes | Shown on the dashboard and in messages |
| **Switch that starts and stops charging** | Yes, or use actions | The only thing HECS really has to have |
| **Start and stop actions** | Instead of the switch | For chargers that need an action, not a switch |
| **Plugged in** | This or the charging power | So HECS never tries to charge a car that is not there. A yes/no sensor or the charger's status text both work. |
| **Charge current** | Recommended | A number in amps that HECS can change. This is what makes solar charging smooth. |
| **Charging power** | This or plugged in. Best to have both. | Proves that charging really started, and keeps the car out of your house's average |
| **Battery level** | Recommended | So HECS knows how much the car needs. Without it, HECS asks for about a third of the battery. |
| **Location** | Optional | A device tracker, person or yes/no sensor. Leaves the car alone when it is charging somewhere else |
| **Wake button** | Optional | Pressed if the car does not answer the first time |
| **Volts, phases, lowest and highest amps** | Yes | To turn amps into kilowatts. Defaults are 230 V, 1 phase, 6 to 32 A. Set the highest to what your wiring allows. |
| **Battery size** | Yes | To know how long a charge takes. Default 60 kWh. HECS measures it afterwards. |
| **Let the home battery charge this car** | Optional, off at first | See [below](#from-the-home-battery) |

If you give neither a switch nor both actions, HECS only watches the car.

Charger and car are often two integrations. Mix them freely: the switch and amps from the
charger, the battery level and location from the car.

### More settings for a car

These are on the car's settings page too. Each one is optional.

| Setting | Meaning |
| --- | --- |
| **Fill from the grid up to** | Bought power stops at this level. Spare sun carries on to the target. Leave it at 100 % to use one limit. On the dashboard it is the **Grid limit** number. |
| **Start on spare sun when it covers** | At 100 % the car waits until spare sun can run it alone. At 50 % it starts when the sun covers half of its lowest charge speed and the grid gives the rest. |
| **Be ready for when it usually leaves** | Off at first. HECS learns when the car leaves on each day of the week and has it charged 15 minutes before. Until it knows a day, it uses the ready-by time. See [how it learns](how-it-learns.md#when-the-car-leaves). |
| **The car's own charge limit** | For a car that stops itself at its own limit. While the car is plugged in at home and HECS looks after it, HECS raises that limit to your target, and can restore your value when unplugged at home. Restoration waits for a confirmed home location when a tracker is configured. |
| **The car's timer: start** and **end** | For a car that cannot be started and stopped from Home Assistant. HECS writes the cheap time it booked into the car's own timer. Choose both or neither. It only writes while the car is plugged in and not charging. |

**Last charge** shows the last session: how much came from the sun, the battery and the grid,
what it cost, and the price per kWh.

## Charging modes

Each car gets its own **Mode**, **Target** and **Ready by**.

| Mode | What it does |
| --- | --- |
| **Off** | HECS leaves this car alone |
| **Solar** | Charges only from sun that would otherwise be sold |
| **Cheap** | Charges when power is cheap, and from spare sun at other times |
| **Smart** | Reaches the target by the ready-by time, in the cheapest hours, and takes spare sun on the way |
| **Now** | Charges now at full speed, whatever it costs |

A new car starts in **Solar** mode with a target of 80 %.

### How solar charging behaves

- It starts when there has been enough spare sun for the car's lowest amps for a minute and a
  half. On one phase at 230 V with 6 A, that is about 1.5 kW. On three phases it is three times
  as much.
- It changes the amps as the sun changes, but not more than every 45 seconds.
- It rides through clouds. It stops after about five minutes without enough sun, sooner if it is
  far short, and waits ten minutes before it starts again. Cars do not like being switched on
  and off all day.
- If your charger cannot change its amps, HECS waits for enough sun to cover full speed. Set
  **highest amps** to a lower number if you want it to start earlier, and set the charger to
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

### From the home battery

Some evenings the home battery holds more than the house will use before the sun is back. With
**Let the home battery charge this car** on, a car in **Solar** mode may take that energy.

- At most 3 kW, and one car at a time. A car that is already charging keeps its place. After
  that, the emptiest car goes first.
- Only energy the plan never touches before the battery is full again, less 2 kWh and the learned
  safety margin. If the plan does not see the battery filling again, nothing is given.
- Not while power is cheap, and not while the battery is being held or charged.
- If the house starts to buy from the grid, the car slows down and then stops.

The car's status then reads *Charging from the home battery, which holds more than the house
needs*. Every kWh loses a little on the way through two batteries, so this is for energy that
would otherwise sit there, not a way to save money every night.

### The real size of the car's battery

The size you typed is often the one on the brochure. HECS measures the real one: on every charge
that lifts the level by 15 points or more, it divides the energy that went in by the points
gained. After three such charges that agree with each other, it uses its own number. The car's status sensor shows
`battery_kwh` and whether it is `battery_measured`.

### Does the car's power sensor tell the truth?

When a charge starts, HECS compares what the car reports with how much the house use rose. After
six charges it shows the result on the car's status sensor as `house_meters_see`, in percent.
Near 100 is right. Under 50 or over 180 gives a message under **Health**, because every sum about
this car is then wrong. See [troubleshooting](troubleshooting.md).

### Manners

- If somebody else started the charge, by hand or from the car's app, HECS lets it run.
- If the car stops by itself twice, HECS takes the hint until you plug it in again.
- When the house is close to its breaker limit, the car slows down first.
- When HECS stops a charge it puts the amps back to the highest, so your next manual charge is
  not slow.

### If the car does not start

HECS tries three times, about a minute and a half apart, and presses the wake button from the
second try. Then it shows *The car did not start charging when asked* and sends an alert if you
chose that one.

## Notes for each brand

| Charger or car | What to pick |
| --- | --- |
| **Tesla** (Tessie, Tesla Fleet, Teslemetry) | I use Tessie. Switch *Charge*, number *Charge current*, button *Wake*, and the car's battery level, location and charging sensors. Set the car's own *Charge limit* at or above your HECS target. |
| **Tesla over Bluetooth** | A local Bluetooth proxy can give you the same controls without the cloud |
| **Tesla Wall Connector** (built in) | Read only. Use it for *Plugged in* and power, and the car for the switch and amps. |
| **OCPP chargers** (OCPP, HACS) | The charge control switch and the *Maximum current* number. Or use actions with `ocpp.set_charge_rate`. |
| **Easee** (HACS) | Use actions, see below |
| **Zappi** (myenergi, HACS) | Zappi has its own solar modes. Use one or the other. For HECS, use actions, see below. |
| **Wallbox** (built in) | Switch *Pause/resume* and number *Maximum charging current* |
| **go-e** (HACS) | The charging current number, and actions that set the force state |
| **OpenEVSE** (built in) | Number for the charge rate, and actions that set the override |
| **KEBA** (built in) | Use actions: `keba.set_current`, `keba.enable`, `keba.disable` |
| **Ohme** (built in) | Ohme plans charging by itself. Use actions that choose its charge mode, and turn its own smart plan off. |
| **BYD cars** | The community *BYD Vehicle* integration from HACS gives the battery level and whether the car is charging. I have not used it myself. Let HECS start and stop the **charger**, with a switch or actions, and use the car only for its battery level. |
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
*Fast* mode does not, set **lowest amps** and **highest amps** to the same number, the speed it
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

Add each one. HECS finishes serving the car that is already charging, then the one with the
lowest battery. Together they stay under your grid connection limit.

If two cars share one charger, add each car with the same switch, and use the location or
plugged-in sensor of **the car** so that HECS knows which one is there.

## Turn off other schedules

Turn off scheduled charging in the car's app and in the charger's app. If they stop the car
while HECS wants it to charge, it looks like a fault.


## When location is uncertain

For a car that can charge elsewhere, configure **Location**. HECS then requires a
confirmed home state to operate that car, including retries, wake requests, timers
and limit changes. When the tracker is away or unavailable, HECS sends no remote
stop either. Do not rely on leaving the home zone to stop a charge. Without a tracker
HECS cannot tell where the car is. A script that has already started can keep
running after a location change. Check the location again in your own script before
any delayed action.
