# Dashboard

HECS writes two things for you, with only the devices you have: a full **Energy** page, and one
**control card** that fits on any dashboard. Both use the cards that come with Home Assistant, so
there is nothing else to install.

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

Run the action again after you add a car, a load or an appliance. The page does not change by
itself, and your own changes are safe until you paste a new one over them.

### After an update

The saved views and control card are copies. Updating HECS leaves those copies alone.
To try updated cards, make a separate dashboard. Run `hecs.get_dashboard` for **Energy** and
again for **Cars**, then `hecs.get_control_card`. Paste each result in the new dashboard.
Check the names and controls there, then copy across any personal changes you want to keep.
HECS looks up the current entity IDs, including ones you renamed.

## A page for the cars

With one or more cars, run the action again with **Which view** set to **Cars**, or in YAML mode:

```yaml
action: hecs.get_dashboard
data:
  view: cars
```

Add it as a second view the same way. You get a page called **Cars**:

- A short line on what each mode does: Off, Spare sun only, Spare sun and cheap power, Ready by a
  set time and Charge now.
- With two or more controllable chargers, group buttons that set their modes together. **Charge
  now** asks first, because it requests charging at any price. Cars with a timer alone are outside the group.
- Who gets the spare sun, first to last. Change the order in HECS's settings.
- For each car, its status and supported controls, including a mode picker, target slider, grid limit,
  ready-by time, charge now, last charge, and a graph of its level and power over the last 12
  hours.

## What is on it

| Part | What you see |
| --- | --- |
| **Plan** | What HECS plans and why, any problem that needs you, the latest review with its date, and a picture of the day ahead |
| **Now** | The mode, Control, the battery command, the price now and when it changes, the house, spare sun, sun still to come, forecast battery surplus, when the battery runs low, forecast curtailment for the rest of today, and the highest half hour this month on a demand tariff |
| **Where the power is going** | Sun to house, sun to battery, sun to grid, battery to house, battery to grid, grid to house and grid to battery, in kW. Only the flows carrying power right now are shown |
| **Money** | Cost and savings today and this month, **Missed this month**: what perfect forecasts would still have saved, the demand charge this month, the value of a stored kWh, the top saving, the latest dated test run and a separate replay with hindsight |
| **Choices** | Household, grid charging, export, reserves, the battery goal and its status, charge now and back to automatic |
| **Safety** | Stepped aside, storm watch, selling stopped, the battery test and its buttons, the trial of control and its end, take control back, and send a test alert |
| **Each car** | Status, mode, target, grid limit, ready-by time, charge now, last charge |
| **Each load** | Status, mode, minutes today, run now |
| **Each appliance** | Running or not, cost and energy of the last run |
| **How well it knows the house** | Confidence score, health, forecast errors, estimated battery size and measured efficiency, where charging slows near full, how careful it is with the sun, always-on use, the plan score, the missed saving and the latest review, and the AI second opinion if you set one up |

Entities that you have turned off are left out. So is a tile with nothing to say yet: the time the
battery runs low when it will not run low, or a forecast error before HECS has measured one.

Some tiles only show while they matter:

- **Stepped aside**, **Storm watch** and **Selling stopped** only while they are on.
- **Forecast solar curtailment remaining today** only when the plan expects some solar energy to be curtailed.
- **Take control back** only while HECS has stepped aside.
- **Stop the battery test** only while the test runs. **Test the battery control** is hidden
  while it runs and in **Watch only**. Without inverter control you cannot start a test or trial.
- **Try control for 24 hours** is hidden in **Watch only**, during a battery test and while **Control** is on.
  **End the trial now** only shows while a trial runs.
- A new number, such as **Top saving** or **Demand charge this month**, only once HECS knows it.
  A house without a demand charge, a battery or storm watch has none of those tiles.

**Watch only** keeps the planning settings available. Changes to modes, limits and targets
are saved and can affect what happens if you enable control later. The **Control** switch
is hidden in this mode. The immediate charge and run buttons require Control to be on.

When you explicitly start a battery test, HECS can send real inverter commands even while
Control is off. If a 24-hour trial is waiting on the result, stopping the test cancels both.

### Reading the numbers

- **Battery command** is the mode HECS tracks. Use the power flows to see where energy is moving.
- **Battery size estimate** can change after one discharge. Check **Confirmed** and
  **Size used for planning**. The planner keeps the configured capacity until the
  estimate has enough consistent deep discharges.
- **Test run saving estimate** compares energy costs on the latest qualifying date using
  decisions HECS made at the time. A negative number means HECS would have cost more.
- **Replay saving with hindsight** assumes perfect forecasts over the dates compared. Neither
  simulation establishes a saving on your bill.

## The control card

![The control card](images/control.png)

This is the one I keep on my phone. It is a single card with everything you look at and everything
you press.

1. Open **Developer tools > Actions**.
2. Choose `hecs.get_control_card` and press **Perform action**.
3. Copy everything below the line `yaml: |`.
4. Open any dashboard, press the pencil, then **Add card**, and choose **Manual** at the bottom of
   the list.
5. Replace what is there with what you copied, and save.

| Part | What you see |
| --- | --- |
| **The top lines** | The mode (learning, ready or in control), how many days are left, what HECS is doing and why, any problem that needs you, and the latest review with its date |
| **Control** | Control, charge from the grid, sell from the battery, household, the reserves, the battery goal and its time, and two buttons: charge the battery now, and back to automatic. There is no switch in the heading, so one tap never turns everything on |
| **Where the power is going** | The flows carrying power right now, in kW |
| **Now** | The battery command, the price and when it changes, spare sun, forecast battery surplus, when the battery runs low, the battery goal status, forecast curtailment for the rest of today, and the highest half hour this month |
| **Safety** | The same safety rows as the page, shown by the same rules |
| **Each car** | Status, mode, target, grid limit, ready-by time, charge now, last charge |
| **Each load** | Status, the advice for air conditioning, minutes today, mode, run now |

It is worked out from your house. A house with no battery has no battery rows and no battery
flows. A house with no solar has no sun rows. No cars, no car block. A pool pump that only has an
energy meter shows its status and minutes, without a mode or a button, because HECS cannot switch
it.

A problem shows in Home Assistant's own yellow warning box, titled **Needs you**, and only while
there is one. Rows with nothing to say stay hidden: a flow carrying no power, or a number HECS
does not know yet. Three rows use a shorter name on the card so they fit on a small phone. **Reserve** is the
battery reserve, **12 h battery surplus** is a forecast and **Advice** is the air conditioning advice.

Run the action again after you add a car or a load.

## The plan picture

The picture is an image entity called **Plan**, so it works in any picture card and in
notifications. It shows the battery level with what the battery will do, the price, and the sun beside what the
house, cars and loads will use.

## Build your own

Every number is an ordinary entity, so any card works. Useful ones to start with:

| Entity | Use it for |
| --- | --- |
| **Plan and reason** | A markdown card: `{{ states('sensor.hecs_plan_and_reason') }}` |
| **Plan** | A picture entity card |
| **Cost today** and **Estimated solar and battery saving today** | Tiles |
| **Power is cheap now** | A coloured tile or a light in the kitchen |
| **Battery runs low at** | A tile. It is unknown without a prediction. Check the plan and meter health before concluding the battery will last. The battery reaching its reserve while power is at its cheapest does not count: on a time of use plan that is the plan buying cheap power on purpose. |
| **Latest review** | A markdown card. One sentence on how the plan did, with the AI's note in its attributes if you use one. Only with a home battery, like the plan score. |
| **Latest plan score** | A gauge from 0 to 100 |
| **Battery goal status** | A markdown card or a tile. It says whether the goal is on track. |
| **Stepped aside** and **Storm watch** | A light or a coloured tile while HECS is careful |
| **Mode** | *Watching*, *Learning*, *Ready for control* or *In control*. Its attributes say how many days are left. |
| **Battery surplus forecast over the next 12 hours** | Estimated kWh above the reserve at the lowest point of the next 12 hours, capped by what is available now |
| **Sun to house**, **Battery to house** and the other flows | Tiles or a glance card. They allocate measured energy to likely paths. Timing differences and conversion losses can leave a residual. |

The **Plan and reason** sensor also carries the plan itself as a list. The following example shows when each slot begins and the estimated battery level at its end.

```yaml
type: markdown
title: Next steps
content: >
  {% for s in (state_attr('sensor.hecs_plan_and_reason', 'plan') or [])[:8] %}
  - **{{ as_datetime(s.start).strftime('%H:%M') }}** {{ s.action }}, ending near {{ s.battery }} %
  {% endfor %}
```

For moving energy lines between sun, battery, house and grid, use Home Assistant's own energy
cards or the popular *Power Flow Card Plus* from HACS beside these. The flow sensors above give
them the numbers.

> **Your entity ids may be different.** Pick them from the list in the card editor. If you already
> had something called HECS, Home Assistant adds a number.


## Protect against peak prices

This battery switch is **off** at first. It appears with grid charging on eligible
systems. Regenerate a saved dashboard to include new controls. Test in Watch only
first. If enabled on a supported fixed plan, HECS may plan extra grid charging
before the highest rate starts. It needs grid charging permission, zero export
prices and at least seven usable earlier days. Switching it off leaves normal
battery planning in place.

Open **Plan and reason** in Developer Tools and look for the `peak_protection`
attribute. A blank value means the current plan has no extra goal. When present,
`by` is the local deadline, `target_soc` the desired percentage and `projected_soc`
the expected percentage then. `history_kwh` and `forecast_kwh` are stored energy
above reserve. `sample_days` and `percentile` describe the historical estimate.
The ordinary `target_soc` outside this group refers to the present action. Neither
value is a measured charge level. See [how the target is chosen](energy-model.md#optional-peak-protection).
