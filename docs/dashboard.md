# Dashboard

## Find HECS after installation or an update

Refresh Home Assistant once as an administrator. Open **Overview** and select **HECS** along the
top. On a narrow screen, scroll the tab bar. The **Where to find HECS** notification links to it.

- **Overview** puts the power diagram beside the compact controls. On a phone the diagram comes
  first. Open **Flow readings and sources** for the underlying sensors.
- **Energy** opens the wider plan, costs, devices and control settings.
- **Cars** appears when a car is configured.

The installer adds one tab to an editable Overview. It leaves generated, YAML and restricted
dashboards alone. In those cases, or if the name or path is already taken, look for **HECS** in
the sidebar. A dashboard of your own at `hecs-home` is never replaced. You can add a panel view
yourself with a single manual card using `type: custom:hecs-home`.

After checking that the new view works, HECS can hide an older shortcut that holds only HECS from
the sidebar. **Settings > Dashboards** still lists the saved dashboard, and **Show in sidebar**
brings the shortcut back. If an older dashboard mixes HECS and your own cards, HECS leaves it for
you to review. This set-up runs once per installation and leaves your later changes alone.

At the end of the HECS tab, an administrator has **Help and diagnostics**, where **Prepare support
report** makes a private file for troubleshooting. See
[report a problem](troubleshooting.md#report-a-problem).

### If a phone shows Configuration error

Version 2.2.0 fixed a cause of this card on slow connections and from outside the house. Reload
the page once after the update. Otherwise, open the notification link and refresh Home Assistant,
and close and reopen the Companion app if it was open during the upgrade.

If the error stays, check **Settings > Dashboards > Resources** in advanced mode. With storage
resources, the four `/hecs-assets/` modules should have the installed version in their URLs. With
YAML resources the frontend loads the modules directly. Look for a failed script in the browser or
Home Assistant logs before replacing any cards. Your saved layouts and automation settings are
separate.

## Add individual views or cards

HECS also generates two views and two standalone cards. **Energy** starts with current power and
the plan ahead. **Cars** starts with the charge level and target. Add the
[power flow card](#power-flow-card) for a live diagram or the [control card](#the-control-card)
for settings and actions. Both use components supplied with HECS.

| Where to go | Question | How to check it |
| --- | --- | --- |
| **Now** | Can I add a load? | Check **Solar to grid**. Select a destination for its source and history. **All flow readings** includes small flows left out of the diagram. |
| **Inspect forecast intervals** | When does a rate change or a battery low occur? | Use the previous and next buttons, the slider or its arrow keys. Home use, flexible demand, grid energy rates and predicted battery level belong to one interval. |
| **Costs** | Would HECS have cost less? | Compare the matched intervals under **Metered vs modelled**. Expand **Meter checks and calculation** to see assumptions and gaps. |
| **Devices** | What is running? | Open a car, room or load reading for the source. Only configured devices appear. |
| **Control** | Can HECS act? | Read the operating mode first. Review permissions, safety, reserves and forecast quality before enabling control. |
| **Cars** | Will the car be ready? | Compare its current level with its target. Check the mode and deadline against the charging history. |

On **Energy > Now**, each band is a route carrying more than 50 W. The numbers on the left total
the displayed routes from each source. A missing meter leaves a gap. **Solar for flexible loads**
can include power already in use. For example, when 5 kW goes into the battery and 0.6 kW goes to
the grid, the exported solar is 0.6 kW. Adding a larger load can change battery or grid use.

If HECS cannot read the battery level, **Now** says so: the battery part of the plan is only a
guess until it can.

The chart shows forecast power in kW and battery percentage at the end of each interval. The
interval table splits home and flexible demand. Rounded parts may differ slightly from the plotted
total. Times use the Home Assistant time zone. Selecting a reading opens the Home Assistant entity
dialogue; Escape closes it. The browser tab remembers the selected section for each user and
dashboard. No readings are saved there.

With [phase monitoring](wizard.md#changing-your-answers) set up, a **Phase monitor** appears on
**Cars**, or on **Devices** under Energy. It only shows readings and sends no commands.

## Make it

1. Open **Developer tools > Actions**.
2. Choose `hecs.get_dashboard` and press **Perform action**.
3. The answer has one field, `yaml`. Copy everything below the line `yaml: |`. The spaces at the
   start of each line may stay.
4. Open the dashboard where you want it, or make a new one under **Settings > Dashboards**.
5. Press the pencil, then the plus sign at the top to add a view.
6. In that window open the three-dot menu and choose **Edit in YAML**.
7. Replace what is there with what you copied, and save.

You now have a page called **Energy**.

A generated page does not change by itself. Run the action again after you add a car, a load, a
room sensor or an appliance, or change **Watch only**. Your own edits are safe until you paste a
new page over them.

### After an update

Restart Home Assistant after installing the update and refresh your browser. If a card is still
missing, you can turn on **Use standard Home Assistant cards** when generating the dashboard or
control card, or supply `classic: true` in the action data. This fallback applies to Energy, Cars
and the control card. The standalone power flow card needs the HECS graphics to load.

Saved views and cards keep their YAML after an update. The graphics use the installed version of
HECS once you refresh. To include new sensors and settings, generate the YAML again.

To try updated cards, make a separate dashboard. Run `hecs.get_dashboard` for **Energy** and again
for **Cars**, then `hecs.get_control_card` and `hecs.get_power_flow_card`. Paste each result in
the new dashboard. Check the names and controls there, then copy across any personal changes you
want to keep. HECS looks up the current entity IDs, including ones you renamed.

## A page for the cars

With one or more cars, run the action again with **Which view** set to **Cars**, or in YAML mode:

```yaml
action: hecs.get_dashboard
data:
  view: cars
```

Add it as a second view the same way. You get a page called **Cars** with:

- A charge meter with current level and target where available. **Set charge target** edits the
  percentage in Home Assistant, and **How the modes work** opens the charging guide.
- With two or more controllable chargers, group buttons that set their modes together. **Charge
  now** asks first, because it requests charging at any price. Cars with a timer alone are not in
  the group.
- Who gets the spare sun, first to last. You change the order in HECS's settings.
- For each car, its status and supported controls, including a mode picker, **Set charge target**,
  grid limit, ready-by time, charge now, last charge, and a graph of its level and power over the
  last 12 hours. A car HECS can start also has
  [**Charge now for**](chargers.md#charge-now-for-a-time-or-an-amount) a time or an amount.

## What is on it

The table lists the parts of the page. The plan and flow rows are on **Now**. Choose **Costs** for
comparisons, **Devices** for rooms and appliances, and **Control** for choices, safety and
learning.

| Part | What you see |
| --- | --- |
| **Plan** | What HECS plans and why, any problem that needs you, the latest review with its date, and a picture of the day ahead |
| **Now** | The mode, Control, the battery command, the price now and when it changes, the house, spare sun, sun still to come, forecast battery surplus, when the battery runs low, forecast curtailment for the rest of today, and the highest half hour this month on a demand tariff |
| **Where the power is going** | Sun to house, sun to battery, sun to grid, battery to house, battery to grid, grid to house and grid to battery, in kW. Only flows carrying power right now are shown |
| **Metered vs modelled** | Household and modelled costs for matching five-minute intervals, decisions, energy, battery adjustments and meter checks |
| **Room forecasts** | Temperatures, 30-minute forecasts, model accuracy and observed comfort for each configured room sensor |
| **Money** | Cost and savings today and this month, **Missed this month** (what you paid above the cheapest price of each day, whether or not that use could have moved), the demand charge this month, the value of a stored kWh, the top saving, the latest dated test run and a separate replay with hindsight |
| **Paid off** | Only once you have typed a cost: the share paid off, what is saved and left, and about which month it is paid off |
| **This year and last** | Once a day has been measured in both years: energy and money on the same days of each, and a range for the rest of the year |
| **Choices** | Household, grid charging, peak price protection, export, reserves, the battery goal and its status, charge now and back to automatic |
| **Safety** | Stepped aside, storm watch, selling stopped, the battery test and its buttons, the trial of control and its end, take control back, and send a test alert |
| **Each car** | Status, mode, target, grid limit, ready-by time, the morning and evening top-up switches, charge now, charge now for, last charge |
| **Each load** | Status, mode, minutes today, run now |
| **Each appliance** | Running or not, cost and energy of the last run |
| **How well it knows the house** | Confidence score, health, forecast errors, estimated battery size and measured efficiency, where charging slows near full, how careful it is with the sun, [always-on use](how-it-learns.md#always-on-use) (the house at rest, without the cars and loads that HECS can switch or that have their own power meter), the plan score, the missed saving and the latest review, **Price forecast error** (live prices, once you [turn it on](forecasts.md)), and the [AI second opinion](ai-comparison.md) if you set one up |

Entities you have turned off are left out, and so is a tile with nothing to say yet, such as a
forecast error before HECS has measured one.

The power flow card needs **House usage now** for its site readings. If you turn that sensor off,
Home, Grid, Solar and Battery show **Unavailable** and the card says which sensor to turn on.
Devices with their own meter still show.

On a demand tariff, the highest half hour of the month and its cost are unknown until HECS has
measured a first half hour that counts.

Some tiles only show while they matter:

- **Stepped aside**, **Storm watch** and **Selling stopped** only while they are on.
- **Forecast solar curtailment remaining today** only when the plan expects to curtail some solar.
- **Take control back** only while HECS has stepped aside.
- **Stop the battery test** only while the test runs. **Test the battery control** is hidden while
  it runs and in **Watch only**. Without inverter control you cannot start a test or trial.
- **Try control for 24 hours** is hidden in **Watch only**, during a battery test and while
  **Control** is on. **End the trial now** only shows while a trial runs.
- A figure such as **Top saving** or **Demand charge this month** only once HECS knows it. A house
  without a demand charge, a battery or storm watch has none of those tiles.

In **Watch only**, the **Planning settings** section keeps limits, targets and other planning
choices available. They can affect what happens if you enable control later. Newly generated views
leave out the **Control** switch, immediate actions, battery command, car mode picker (which
includes **Charge now**) and group buttons. You can still send a test alert. Generate both views
and the control card again after changing this setting.

When you start a battery test, HECS can send real inverter commands even while Control is off. If
a 24-hour trial is waiting on the result, stopping the test cancels both.

### Reading the numbers

**Metered vs modelled** reads the **Five-minute comparison** sensor. Each result covers only the
matching five-minute intervals from the last 30 local calendar days. Check the matched hours,
rejected intervals, first and last timestamps and status before using it. Gaps can leave a small
sample even when the first and last timestamps are weeks apart. The current decision explains what
HECS would do now. The comparison pauses during control and testing.

The first cost uses the electricity the house imported and exported. The second models the same
loads under HECS battery decisions. Both exclude fixed charges. HECS subtracts the value of extra
energy left in the modelled battery and adds the difference in battery wear. A positive difference
is a modelled saving and a negative one an extra cost. With no matched intervals, the cards leave
the costs out.

- **AC imbalance** adds up absolute differences between incoming and outgoing energy. A house load
  derived from the same meters cannot provide an independent check.
- **Stored energy change** is the measured battery change minus the change predicted from power
  and efficiency. Sensor accuracy, timing and battery assumptions all matter.
- **Solar overlap** flags earlier grid charging followed by exported solar. The amount is a
  possible overlap in kWh. It cannot establish a cash saving.

**Room forecasts** uses the friendly names of configured indoor sensors. Each room shows its
current reading and the target time of its 30-minute forecast. A forecast can use the learned
model or hold the starting temperature steady. Compare their mean absolute errors on the same
scored periods; lower is better. The comfort totals cover observed hours since the current comfort
band was set. One hour at 2 °C above the band adds 2 °C·h above it. Gaps in a room's readings do
not count.

### Other estimates

- **Backup time estimate** assumes a constant base load of at least 0.2 kW, no new solar power and
  discharge down to the configured minimum. It cannot tell which circuits will work during an
  outage.
- **Less sun and higher household demand** shows what could happen under those conditions if HECS
  kept the plan and flexible loads unchanged. Room for solar input is the AC energy the battery
  could take now. The scenario appears only when data is available.
- **Battery command** is the mode HECS tracks. Use the power flows to see where energy is moving.
- **Battery size estimate** can change after one discharge. Check **Confirmed** and **Size used
  for planning**. The planner keeps the configured capacity until the estimate has enough
  consistent deep discharges.
- **Test run saving estimate** compares energy costs on the latest qualifying date using decisions
  HECS made at the time. A negative number means HECS would have cost more.
- **Replay saving with hindsight** assumes perfect forecasts over the dates compared. Neither
  simulation establishes a saving on your bill.

## Power flow card

This read-only card shows what is drawing power now. It works in **Watch only**.
[See the card with simulated readings](images/power-flow.png).

1. In **Developer tools > Actions**, run **Get a power flow card** (`hecs.get_power_flow_card`).
2. Copy the YAML below `yaml: |`. Keep it private: it includes device names and entity IDs.
3. Edit a dashboard, choose **Add card > Manual**, paste the YAML and save.

**Home** already includes the devices shown, so adding them to Home would count them twice. The
arrows give direction and the numbers give power. Open **Flow readings and sources** to check the
individual readings, and select one to inspect its Home Assistant entity. Solar and Grid open the
path that carries most of their power, so its number can be smaller than the total. Battery does
the same when it has no level sensor. The first five devices appear around Home, and any others
below the diagram.

The time beside **HECS** shows when the integration sampled the site. Individual meters can report
at different times. HECS uses the site totals where available. The paths between meters are
estimates. Older sensors without totals use the sum of the relevant paths, and a missing path can
leave that sum unavailable.

If Home Assistant disconnects, the site sample is invalid or a timestamped sample reaches five
minutes old, the main power readings show **Unavailable**. A wrong clock on the phone or tablet
can cause this too, and the card then asks you to check the clock. A lost connection also hides
device readings. If the estimated paths differ from the totals by more than 5 W and 1%, the card
flags it. Check for readings taken at different times, or importing and exporting at once on
separate phases.

### Add a clamp or a temperature reading

For a device with a clamp meter, choose its **power** sensor in W or kW. A reading in amps or
accumulated kWh cannot give the card a power value. **Check meter** means the sensor reads below
zero: check that it is the right sensor and that the clamp faces the right way.

To show a separate circuit on this card only, append an item under the generated `devices:` list.
If it reads `devices: []`, remove the brackets first. Use a unique key and replace the example
entity ID.

```yaml
- key: circuit_meter
  name: Circuit
  kind: load
  power: sensor.circuit_power
```

If the device is already listed, edit its `power` field instead. This changes the display only.
HECS never uses the rated wattage as a live reading.

- **Heating and cooling.** With one indoor sensor HECS uses that temperature. With several rooms,
  set the device's `temperature` to the room sensor you want. Otherwise the card can use the
  `climate` entity's current temperature. Without a power sensor, it can show the current activity
  or mode.
- **Car.** Set `tracker` to a vehicle tracker or a dedicated at-home binary sensor. The car is
  home at `home` or, for a binary sensor, `on`. An away status, an unplugged car or missing home
  confirmation hides charging power on the diagram. The charge percentage can still appear.
  **Check plug** means the plug reports disconnected while the meter reads at least 300 W; check
  the raw charger reading under **Flow readings and sources**. Keep the HECS car status sensor
  turned on. Without it the card cannot tell whether the location is up to date, and shows
  **Location unknown**. **Plug unknown** or **Power unknown** means HECS has no report from home
  yet, for example just after the car arrives from a public charger.

Readings update automatically. After adding, removing or renaming devices or changing their
sensors, run the action again. Compare the new YAML with your saved card and carry over any manual
edits before replacing it.

## The control card

![The control card](images/compact.png)

The compact card uses the same sections as Energy. Select **Control** to review an action before
using its Home Assistant dialogue.

1. Open **Developer tools > Actions**.
2. Choose `hecs.get_control_card` and press **Perform action**.
3. Copy everything below the line `yaml: |`.
4. Open any dashboard, press the pencil, then **Add card**, and choose **Manual** at the bottom of
   the list.
5. Replace what is there with what you copied, and save.

| Part | What you see |
| --- | --- |
| **The top lines** | Stage, current decision and active problems. Open **Costs** for the comparison or **Control** for reviews. |
| **Control** | Control, grid charging, peak price protection, battery export, household, reserves, battery goal and time, charge now and back to automatic. There is no switch in the heading. Watch only shows planning settings. |
| **Where the power is going** | The flows carrying power right now, in kW |
| **Now** | The battery command, the price and when it changes, spare sun, forecast battery surplus, when the battery runs low, the battery goal status, forecast curtailment for the rest of today, and the highest half hour this month |
| **Safety** | The same safety rows as the page, shown by the same rules |
| **Each car** | Status, mode, target, grid limit, ready-by time, the morning and evening top-up switches, charge now, charge now for, last charge |
| **Each load** | Status, the advice for air conditioning, minutes today, mode, run now |

The card is built from your house. A house with no battery has no battery rows or battery flows.
A house with no solar has no sun rows, and with no car there is no car block. A pool pump that
only has an energy meter shows its status and minutes, without a mode or a button, because HECS
cannot switch it.

An active problem appears above the readings; the standard layout labels it **Needs you**. Rows
with nothing to say stay hidden, such as a flow carrying no power or a number HECS does not know
yet. The standard card shortens some names so they fit on a small phone. For example, **Reserve**
is the battery reserve, **12 h battery surplus** is a forecast and **Advice** is the air
conditioning advice.

Run the action again after you add a car or a load.

## The plan picture

The picture is a scalable image entity called **Plan**, so it works in any picture card and in
notifications. It shows the battery level with what the battery will do, the price, and the sun
beside what the house, cars and loads will use.

## Build your own

Every number is an ordinary entity, so any card works. Useful ones to start with:

| Entity | Use it for |
| --- | --- |
| **Plan and reason** | A markdown card: `{{ states('sensor.hecs_plan_and_reason') }}` |
| **Plan** | A picture entity card |
| **Cost today** and **Estimated solar and battery saving today** | Tiles |
| **Power is cheap now** | A coloured tile or a light in the kitchen |
| **Battery runs low at** | A tile. It is unknown without a prediction, so check the plan and meter health before concluding the battery will last. Reaching the reserve while power is at its cheapest does not count: on a time of use plan that is the plan buying cheap power on purpose. |
| **Latest review** | A markdown card. One sentence on how the plan did, with the AI's note in its attributes if you use one. Only with a home battery, like the plan score. |
| **Latest plan score** | A gauge from 0 to 100 |
| **Battery goal status** | A markdown card or a tile. It says whether the goal is on track. |
| **Stepped aside** and **Storm watch** | A light or a coloured tile while HECS is being careful |
| **Mode** | *Watching*, *Learning*, *Ready for control* or *In control*. Its attributes say how many days are left. |
| **Battery surplus forecast over the next 12 hours** | Estimated kWh above the reserve at the lowest point of the next 12 hours, capped by what is available now |
| **Sun to house**, **Battery to house** and the other flows | Tiles or a glance card. They allocate measured energy to likely paths. Timing differences and conversion losses can leave a residual. |

The **Plan and reason** sensor also carries the plan itself as a list. This example shows when
each slot begins and the estimated battery level at its end.

```yaml
type: markdown
title: Next steps
content: >
  {% for s in (state_attr('sensor.hecs_plan_and_reason', 'plan') or [])[:8] %}
  - **{{ as_datetime(s.start).strftime('%H:%M') }}** {{ s.action }}, ending near {{ s.battery }} %
  {% endfor %}
```

The [power flow card](#power-flow-card) draws the routes between solar, battery, Home and the
grid. You can also use the individual flow sensors in other cards.

> Your entity IDs may be different. Pick them from the list in the card editor. If you already had
> something called HECS, Home Assistant adds a number.

## Protect against peak prices

This battery switch is **off** at first. It appears with grid charging on eligible systems.
Generate a saved dashboard again to include new controls, and try it in Watch only first. On a
supported fixed plan, HECS may then plan extra grid charging before the highest rate starts. It
needs grid charging permission, **Sell from the battery** off, zero export prices and at least
seven usable earlier days. Switching it off leaves normal battery planning in place.

Open **Plan and reason** in Developer Tools and look for the `peak_protection` attribute. A blank
value means the current plan has no extra goal. When present, `by` is the local deadline,
`target_soc` the desired percentage and `projected_soc` the percentage expected then.
`history_kwh` and `forecast_kwh` are stored energy above reserve. `sample_days` and `percentile`
describe the historical estimate. The ordinary `target_soc` outside this group refers to the
present action. Neither value is a measured charge level. See
[how the target is chosen](energy-model.md#optional-peak-protection).

The **Peak protection** details under Energy show the desired and projected charge level.
`extra_overnight_kwh` is additional stored energy supported by both the forecast and the
historical test. `overnight_test_days` counts earlier tests. `overnight_test_value` is the total
model advantage in the configured currency on those tests, and cannot be read as actual savings.

Each eligible car has separate evening and morning switches. The status line identifies the
vehicle location, plug state and session owner. If a power reading cannot belong to that home
charger, HECS withholds it from the card and the home energy balance. See
[overnight EV charging](chargers.md#top-up-before-morning-solar) for the separate switch under
Cars.

A pool with a configured power meter counts confirmed motor time. Its status attributes include
the runtime source, power confirmation, minutes still needed and energy that could not be
scheduled. A switch alone gives an estimate. Motor power alone cannot establish water flow.
