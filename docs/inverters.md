# Inverters and batteries

There are two ways to let HECS work with your battery.

1. **Connect directly.** HECS talks to the inverter over your home network. There is nothing
   else to install. It knows SolaX, iStore, Huawei, Fronius, Sungrow, Sigenergy, Victron and
   GoodWe. Start with [Connect your inverter directly](connect.md).
2. **Through an integration you already use.** HECS presses the same buttons you could press
   in Home Assistant. Install the integration for your inverter, and check that you can
   control the battery by hand with it. **The rest of this page is about this way.**

If both are possible, use the one that already works for you. Only one of them should control
the battery.

> **Tested status.** These connections are based on manufacturer specifications
> and integration documentation. Most have only been tested on simulated equipment. Follow
> [Test it safely](#test-it-safely) to verify compatibility with your inverter.

## What has been tested on real equipment

So far one connection has been tried on a real inverter: the direct one to a Fronius GEN24.
**Simulation** means a pretend inverter, or pretend Home Assistant entities, inside the automatic
tests. It shows that HECS sends what it means to send. It cannot show that your inverter obeys.
**In HECS since** is the version that first had the connection. The battery test is in HECS since
2.0.0.

| Connection | Tested in simulation | Tested on a real inverter | Reading proven there | Battery test passed there | In HECS since |
| --- | --- | --- | --- | --- | --- |
| Direct: SolaX generation 4 and later | Reading and control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Direct: SolaX generation 3 | Reading | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Direct: iStore and Huawei | Reading and control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Direct: Fronius GEN24 | Reading and control | Symo GEN24 10.0, with HECS 2.2.1. [What happened](#fronius-gen24-the-first-real-test) | Battery power | Hold and charge. Selling not tried | 1.0.0 |
| Direct: Sungrow SH | Reading and control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Direct: Sigenergy | Reading and control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Direct: Victron with a GX device | Reading and control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Direct: GoodWe ET, EH, BT, BH | Reading and control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Direct: SolarEdge, SMA and other SunSpec | Reading | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Fronius GEN24 or Verto | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Fronius GEN24, hold only | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Sungrow SH | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Sigenergy | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: SolaX | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Huawei SUN2000 with LUNA2000 | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: SolarEdge StorEdge | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Tesla Powerwall | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Enphase IQ Battery | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: GoodWe ET, EH, ES | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Fox ESS H1, H3, KH | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Deye, Sunsynk, Sol-Ark | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Victron ESS | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |
| Preset: Growatt MIN, MOD, MIC | Control | Not yet | Nothing yet | Nothing yet | 1.0.0 |

Your own [custom actions](#custom-actions) depend on what you write, so they are not listed.

### Fronius GEN24, the first real test

I ran the battery test once, on a Symo GEN24 10.0, over the direct connection.

Hold and charge both passed. The battery was giving the house 0.9 kW, and when HECS asked it to
hold, that dropped to 0.0 kW. Then HECS asked for 1.0 kW from the grid and the battery took 0.9 kW.
Selling was not part of this run. Afterwards I read the inverter's storage settings again, and they
were the same as before.

There is one thing I can't explain. Within seconds of the end of the test, the inverter stopped
answering on the network. It came back by itself after about five minutes, with no error. The house
ran on grid power until the battery took over again, about seven and a half minutes in all. The
same command had been sent after the hold step without any trouble, and other systems were connected
to the inverter too. So I can't say whether HECS caused it.

If you test a GEN24, first stop everything else that writes to the inverter. Pick a time when a few
minutes on grid power don't matter. If yours drops off as well, please tell me.

### Add yours

The battery test shows whether your battery really follows HECS. It does not need
**Control** on.

1. First turn off everything else that controls the battery. See [Only one boss](#only-one-boss).
2. Turn **Watch only** off. The test is refused while it is on.
3. After dark, press **Test the battery control** on the HECS device.

The test moves the battery. It asks it to hold, then to charge from the grid, then to sell.
Selling is only tried if you allow selling and the battery level has reported in the last six
hours. Each step asks for at most 1 kW and lasts about two minutes, with a short rest before
it. The whole test takes about nine minutes at most. Then the battery goes back to normal.
**Stop the battery test** ends it at once. [The battery test](safety.md#the-battery-test) has
the details.

To share the result:

1. Open the **HECS** tab, expand **Help and diagnostics** and choose **Prepare support
   report**.
2. Copy only the part called `battery_test`. It holds the HECS version, the kind of
   connection, the maker where HECS knows it, and how each step went. It has no serial
   numbers and no addresses. It is the only part that is meant for a public page. If its
   result is `unknown`, HECS cannot tell whether the last test ran on the settings you have
   now. Run the test again.
3. Keep the rest of the report private. It shows your energy use, your prices and the hours
   ahead.
4. Paste it in a
   [hardware result](https://github.com/araspa/ewma-hecs/issues/new?template=hardware.yml)
   and add the make and model. A failed test is as useful as a passed one.

## The four things HECS can ask for

| Mode | What it means | When HECS uses it |
| --- | --- | --- |
| **Self-use** | The inverter's normal mode. Sun runs the house, spare sun fills the battery, the battery runs the house at night. | Most of the time |
| **Hold** | The battery does not discharge. The house runs on the grid. | Power is cheap now and dear later, so the battery is worth saving |
| **Charge** | The battery fills from the grid at a set power. | The sun will not be enough, and this is a cheap time |
| **Export** | The battery sells to the grid. | Only if you turn on **Sell from the battery**, and only when it pays after losses |

Your battery only needs **self-use** plus one other. HECS plans with whatever yours can do.

## Pick a preset

In the wizard, HECS looks at which integrations you have and suggests a preset. It then
suggests the right entity for each part. Check every one before you go on.

| Preset | Home Assistant integration | Modes | Sets the charge power | What you pick |
| --- | --- | --- | --- | --- |
| Fronius GEN24 or Verto | Fronius Modbus (HACS) | Charge, hold, export | Yes | Storage control mode, grid charge power, grid discharge power (optional) |
| Fronius GEN24, hold only | Fronius (built in) | Hold | No | Battery discharge power limit, and the switch that turns the limit on |
| Sungrow SH | Sungrow SHx Modbus package (YAML) | Charge, hold, export | Yes | EMS mode, battery forced charge/discharge, its power |
| Sigenergy | Sigenergy Local Modbus (HACS) | Charge, hold, export | Yes, with the limits | Remote EMS switch, remote EMS control mode, maximum charging and discharging limits (optional) |
| SolaX | SolaX Modbus (HACS) | Charge, hold, export | Yes | Remote control power control, active power, autorepeat duration, trigger button |
| Huawei SUN2000 with LUNA2000 | Huawei Solar (HACS) | Charge, hold, export | Yes | The battery device, maximum discharging power |
| SolarEdge StorEdge | SolarEdge Modbus (HACS) | Charge, hold, export | Yes, with the limits | Storage control mode, storage command mode, charge and discharge limits (optional) |
| Tesla Powerwall | Teslemetry, or Tesla Fleet (both built in) | Charge, hold | No | Backup reserve, grid charging switch, operation mode (optional) |
| Enphase IQ Battery | Enphase Envoy (built in) | Charge, hold | No | Storage mode, charge from grid, reserve battery level |
| GoodWe ET, EH, ES | GoodWe (built in) | Charge, hold, export | No | Operation mode, depth of discharge |
| Fox ESS H1, H3, KH | Fox ESS Modbus (HACS) | Charge, hold, export | Yes | Force charge mode, force charge power, force discharge power (optional), minimum charge on grid |
| Deye, Sunsynk, Sol-Ark | Solarman or Sunsynk (HACS) | Charge, hold | No | The charge level and the charging choice of **all six** programs |
| Victron ESS | Victron GX (built in) | Charge, hold | Yes | Grid setpoint, maximum charge power, ESS minimum charge |
| Growatt MIN, MOD, MIC | Growatt Server (built in, cloud) | Charge, hold | No | The inverter device, AC charge switch |
| Something else | Anything | Whatever you write | If you use it | [Your own actions](#custom-actions) |
| Just watch: do not control my battery | None | None | | Nothing. HECS only advises. |

Export only appears when the entities that set the export power are there too. Selling without
a power setting could empty the battery by surprise.

## Notes for each brand

With a hybrid inverter and no house power sensor, HECS works out the house use from solar, grid
and battery. What is lost in the inverter and the battery can then count as house use, so the
house use can read a little high.

### What happens if Home Assistant stops in the middle

When HECS or Home Assistant stops in the normal way, HECS gives the battery back first. A
power cut or a crash gives it no chance. What happens then depends on the brand:

- Goes back by itself: Huawei charge and export orders last 30 minutes. A Huawei
  hold stays until something changes it. SolaX orders are
  sent with a repeat time of 30 minutes. HECS renews orders about every ten minutes. A battery level that the inverter already reports is not written again.
- Stays where it was: the others keep the last setting until something changes it. When
  Home Assistant is back, HECS remembers what it ordered and carries on or lets go.

If your Home Assistant often goes down without warning, fix that before you let anything
control a battery.

### Fronius GEN24 and Verto

- Turn on Modbus TCP in the inverter's own web page, and allow control over Modbus there.
- This preset gives full control. **The inverter has no timer in this mode**, so a forced
  charge goes on until something ends it.
- The power numbers only exist while their mode is selected. HECS picks the mode first and
  then waits up to 20 seconds for the number to appear.
- Do not use time-of-use battery rules in the inverter's web page at the same time.
- HECS writes only through the entities you picked, with the integration's own
  actions. It changes the storage control mode, then the power. Each order is repeated about
  every ten minutes, so a change made in the Fronius web page while HECS has an order out is
  undone. Turn **Control** off before you change things there.
- To stop selling below zero, the export limit has to be turned on in the
  inverter, at your normal value. HECS then changes only the number. It does not turn the limit
  on or off. See [Export limits](#export-limits).

### Fronius, built-in integration

- Hold only. HECS sets the battery's discharge power limit to zero and turns the limit on.
- This still helps: it saves the battery for dear hours. It cannot buy cheap power.

### Sungrow

- The well-known Sungrow SHx Modbus package makes these entities with YAML. Copy the whole
  package, not only the sensors.
- With this preset, hold uses forced mode with no charge or discharge. While it is on, spare sun
  goes to the grid, not into the battery. HECS plans holds for times when there is little spare
  sun. The [direct connection](connect.md) does not have this limit.

### Sigenergy

- HECS turns on remote EMS for an order and off again when it lets go.
- Hold is *Standby*. The battery neither charges nor discharges.
- Choose both limit entities if you have them. Without them the battery charges at whatever
  power it likes.
- **Remote EMS and Amber SmartShift exclude each other.** Turning on remote EMS for Home Assistant
  turns SmartShift off. If you want SmartShift to keep running the battery, set HECS to **Watch
  only** under *Your house*. See [Amber Electric](power-plans.md#amber-electric).
- **In a virtual power plant (VPP)?** The VPP needs to run the battery itself. Changing the work
  mode over Modbus can take the battery out of VPP mode. Use **Watch only** while you are in one.

### SolaX

- Use the *mode 1* remote control entities. They are often hidden by default, so you may have
  to enable them on the device page.
- When a step of an order fails, HECS does not press the integration's send button, which could
  send the old order again.

### Huawei

- This is for iStore too. iStore inverters are made by Huawei.
- Choose the **battery** device, not the inverter.
- The Huawei integration needs the installer login to make these settings available. Its own
  documents explain how.

### SolarEdge

- The storage settings must be switched on in the integration's options.
- HECS uses *Remote control* as the storage control mode and puts it back to *Maximize self
  consumption* when it lets go.

### Tesla Powerwall

- HECS charges by allowing grid charging and raising the backup reserve to the target. It
  holds by setting the reserve to the present charge level.
- Tesla decides the power. You cannot set it.
- Some regions and some installations do not allow charging from the grid.
- HECS uses *Self-consumption*. Do not switch to *Time-Based Control* yourself.
- When HECS lets go, the backup reserve is set to the **Battery reserve** you chose in HECS, not to
  the value it had before.

### Enphase

- Charging uses *Full backup* mode with charging from the grid allowed. Enphase decides the
  power.
- Changes can take some minutes to reach the battery.
- When HECS lets go, the reserve is set to the **Battery reserve** you chose in HECS.

### GoodWe

- Charging uses *Eco charge* mode, holding lowers the allowed depth of discharge.
- HECS does not set the power for the eco modes, so set it once in the integration.

### Fox ESS

- A Modbus connection is needed. The cloud integration cannot do this.
- When HECS lets go, the minimum charge level is set to the **Battery reserve** you chose in HECS.

### Deye, Sunsynk and Sol-Ark

- These inverters follow six time programs a day. HECS writes the same setting in **all six**,
  whatever their times are. Write down your own settings first if you want them back.
- Turn on time-of-use in the inverter, or the programs do nothing.

### Victron

- Needs an ESS set-up. HECS raises the grid setpoint and limits how fast the battery may
  charge.
- Set your grid connection limit in HECS correctly. HECS raises the grid setpoint up to that
  number, 20 kW at most.
- When HECS lets go, the minimum charge level is set to the **Battery reserve** you chose in HECS.

### Growatt

- For MIN, MOD and MIC inverters, through Growatt's cloud. It can be slow, and it stops
  working when the cloud does.
- HECS uses time segment 9 and turns it off when it lets go. Keep segment 9 free.

## Custom actions

If your inverter is not in the list, but you can control it from Home Assistant, choose
**Something else: I will choose the actions**. You then build a small list of actions for each
mode, in the same editor as any automation.

- **Back to normal is required.** HECS will not take the battery if it cannot give it back.
- Fill in only the modes you want. HECS plans with those.
- HECS sends an order again about every ten minutes, so it must be safe to repeat.
- **Your actions must reach the end.** If a condition is not met, a wait runs out or a stop
  reports an error, HECS counts the order as failed and tries again. To skip a step on purpose,
  put it inside an *if* block.

You can use these values in your actions:

| Value | Meaning |
| --- | --- |
| `{{ mode }}` | `self_use`, `hold`, `charge` or `export` |
| `{{ power_w }}` | How fast to charge or export, in watts |
| `{{ power_kw }}` | The same in kilowatts |
| `{{ target_soc }}` | Charge level to reach, in percent |
| `{{ soc }}` | Charge level now, in percent |
| `{{ min_soc }}` | Your lowest allowed level, in percent |
| `{{ duration_min }}` | 30. Use it if your inverter's order can end by itself. |

**If your inverter has a timer, use it.** Then a forced charge ends by itself if Home
Assistant disappears.

The entity names in these examples are made up. Replace them with yours.

### AlphaESS

The usual AlphaESS integrations give you switches for forced charge and forced discharge, and
numbers for power, time and the level to stop at.

Charge:

```yaml
- action: input_number.set_value
  target:
    entity_id: input_number.alphaess_force_charging_power
  data:
    value: "{{ power_kw }}"      # use power_w if yours is in watts
- action: input_number.set_value
  target:
    entity_id: input_number.alphaess_force_charging_duration
  data:
    value: "{{ duration_min }}"
- action: input_number.set_value
  target:
    entity_id: input_number.alphaess_force_charging_cutoff_soc
  data:
    value: "{{ target_soc }}"
- action: input_boolean.turn_on
  target:
    entity_id: input_boolean.alphaess_force_charging
```

Self-use:

```yaml
- action: input_boolean.turn_off
  target:
    entity_id:
      - input_boolean.alphaess_force_charging
      - input_boolean.alphaess_force_discharging
```

### Solis

Many Solis set-ups charge by a *timed charge* slot with a current in amps. Turn watts into
amps by dividing by the battery voltage, here 50 V.

Charge:

```yaml
- action: number.set_value
  target:
    entity_id: number.solis_timed_charge_current
  data:
    value: "{{ [(power_w / 50) | round(0), 60] | min }}"   # 60 A is this battery's limit
- action: switch.turn_on
  target:
    entity_id:
      - switch.solis_allow_grid_charge
      - switch.solis_time_of_use
```

Set the timed charge slot to run all day first, once, by hand. HECS decides when the switch is
on.

Self-use:

```yaml
- action: switch.turn_off
  target:
    entity_id:
      - switch.solis_allow_grid_charge
      - switch.solis_time_of_use
```

### Fronius GEN24 with Home Assistant's own Modbus

You can control a GEN24 without any extra integration by writing its SunSpec storage registers
(the *int + SF* model). Home Assistant counts addresses from zero, so these are one lower than
in the Fronius table.

| Address | Name | Use |
| --- | --- | --- |
| 40348 | StorCtl_Mod | 0 no limits, 2 limit discharging, 3 limit both |
| 40350 | MinRsvPct | Lowest charge level |
| 40355 | OutWRte | Discharge limit, 10000 = 100 % |
| 40356 | InWRte | Charge limit, 10000 = 100 % |
| 40358 | RvrtTms | Seconds until the inverter drops the limits |
| 40360 | ChaGriSet | 1 allows charging from the grid |

The limits are a share of the battery's maximum charging power. A *negative* discharge limit
forces the battery to charge. In the example the maximum is 10000 W, so watts and register
numbers happen to be equal. Change only the first `10000`, the one after `power_w /`, to your own maximum.

Charge:

```yaml
- variables:
    raw: "{{ [(power_w / 10000 * 10000) | int, 10000] | min }}"
- action: modbus.write_register
  data:
    hub: gen24
    slave: 1
    address: 40360
    value: [1]
- action: modbus.write_register
  data:
    hub: gen24
    slave: 1
    address: 40355
    value: ["{{ 65536 - raw }}", "{{ raw }}"]
- action: modbus.write_register
  data:
    hub: gen24
    slave: 1
    address: 40348
    value: [3]
```

Hold:

```yaml
- action: modbus.write_register
  data:
    hub: gen24
    slave: 1
    address: 40355
    value: [0, 10000]
- action: modbus.write_register
  data:
    hub: gen24
    slave: 1
    address: 40348
    value: [2]
```

Self-use:

```yaml
- action: modbus.write_register
  data:
    hub: gen24
    slave: 1
    address: 40355
    value: [10000, 10000]
- action: modbus.write_register
  data:
    hub: gen24
    slave: 1
    address: 40348
    value: [0]
```

Writing registers is for people who are comfortable with it. A wrong number goes straight to
your inverter. Read one register first and check that it matches what the inverter's web page
says.

## Export limits

HECS can stop the house selling while the selling price is below zero. See
[Negative prices](safety.md#negative-prices). For that it needs one thing from your inverter's
integration: the export limit as a **number** entity it can change. An `input_number` also works,
if an automation of yours passes it on. HECS writes it with `set_value`, in whatever unit the
entity uses, and reads it back to check.

| Integration | Export limit as a number |
| --- | --- |
| Fronius Modbus (HACS) | Yes. The limit must be turned on in the inverter first |
| SolaX Modbus (HACS) | Yes |
| Sungrow SHx Modbus package | Yes |
| GoodWe (built in) | Yes |
| SolarEdge Modbus (HACS) | Yes, as the site limit, with power control turned on |
| Fronius (built in) | No. It has no export limit |
| Tesla Powerwall | No. Export is a choice of three, not a number |
| Enphase Envoy | No |
| Huawei Solar (HACS) | Not as a plain number. Use an `input_number` and your own automation |
| Others | Look for a number entity named like export limit or feed-in limit |

This list is from the integrations' own documentation. None of it has been checked on real
hardware with HECS yet. Before you turn it on, change the number by hand and watch the inverter
obey it.

- Some inverters cannot go all the way to 0. If the value read back is 5 % or less of your own
  value, HECS counts it as 0.
- If the inverter keeps putting the old value back, HECS gives up, puts your value back and
  **Health** says so.

## Test it safely

Do this in daylight, while you are home and have half an hour.

1. Finish the wizard and leave it in learning mode for a few days. Check that the battery power
   on the dashboard goes up when the battery charges.
2. With your inverter's integration, try a charge **by hand** and put it back. If that does
   not work, HECS cannot do it either.
3. Turn on **Control**.
4. Go to **Developer tools > Actions**, choose **EWMA + HECS: Charge the battery** (`hecs.charge_battery`),
   set the power to 1 kW and the hours to 0.5, and run it.
5. Watch the battery power. It should start charging within a minute or two. HECS checks this
   too. If the battery did not react, the *Health* sensor says so after a few tries.
6. Press **Back to automatic**. The battery should return to normal.
7. Look in your inverter's own app and check that everything is back as it was.
8. If your inverter works, or does not, please [share the result](#add-yours).

**Test the battery control** on the HECS device does steps 4 to 6 for you, without **Control** on,
at no more than 1 kW. Run it after dark. See [The battery test](safety.md#the-battery-test).

## Numbers the wizard needs

- **Size (kWh).** The usable size from the data sheet. HECS uses it until it has measured the
  real one.
- **Fastest charge** and **Fastest discharge** (kW). The lower of what the battery and the inverter can do.
- **Lowest level (%).** The level at which your inverter stops discharging. Use the same number
  as in the inverter's app.

## BYD batteries

A BYD Battery-Box has no controls of its own that HECS could use. The inverter it is
wired to decides when it charges, so everything goes through the inverter.

**What to do**

1. In the wizard, pick the **inverter**, not BYD.

   | Your inverter | What HECS can do |
   | --- | --- |
   | Fronius GEN24 | Charge, hold and sell. [Directly](connect.md), or through Fronius Modbus. |
   | GoodWe ET, EH, BT, BH | Charge and hold, directly. Sell through the GoodWe integration. |
   | Victron with a GX device | Charge, hold and sell |
   | SMA | Read only. Use **Just watch**, or your own actions. |
   | Kostal, Solis and others | [Your own actions](#custom-actions) |

2. On a Fronius, open the inverter's own web page, go to **Communication > Modbus**, turn on
   Modbus TCP and allow inverter control. Without that it can be read and not driven.
3. Type the **size**. It is the number of modules times the size of one.

   | Battery-Box | One module | Example |
   | --- | --- | --- |
   | Premium HVS | 2.56 kWh | 4 modules are 10.2 kWh |
   | Premium HVM | 2.76 kWh | 8 modules are 22.1 kWh |
   | Premium LVS | 4 kWh | 3 modules are 12 kWh |

   Two or three towers side by side add up. HECS measures the real size later and uses that.
4. Type the **fastest charge and discharge**. Use the lower of what the battery's data sheet and
   the inverter allow. The inverter is usually the limit.
5. Set the **lowest level** to the same number as the inverter's own minimum, or higher. If HECS
   plans below what the inverter allows, the last part of every plan is wrong.

**Good to know**

- A Fronius now and then charges a BYD battery to full to check its level, and ignores orders
  while it does. HECS sees that the battery is not following, says so under **Health**, and waits.
- There are community integrations that read the Battery-Box itself, for cell voltages and
  temperatures. HECS does not need one. The inverter's battery level and power are enough.
- Turn off time-of-use battery rules in the inverter's web page. See the next part.

## Only one boss

Turn off everything else that controls the battery: other automations, other energy managers,
the smart or AI mode in the battery's app, and any virtual power plant. Two controllers will
undo each other's work every few minutes.
