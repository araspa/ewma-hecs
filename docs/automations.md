# Actions and automations

HECS has thirteen actions. Try them under **Developer tools > Actions**.

> **Entity names in the examples may differ from yours.** Type `hecs` in the entity picker to see
> the real ones. Where you see `YOUR_..._DEVICE`, use the visual editor and pick the device. It
> fills in the code.

## The actions

Actions that change something need a person who may control HECS. A read-only user gets an
error. Automations are not affected.

### `hecs.best_time`

Finds the cheapest time in the plan to run something without a break. Gives an answer and changes
nothing.

| Field | Needed | Meaning |
| --- | --- | --- |
| `minutes` | Yes | How long it runs, 1 to 1440 |
| `power` | Yes | How much it uses, 0.05 to 50 kW |
| `before` | | It must be finished by this time |

The answer has `start`, `end`, `cost` and `cost_if_started_now`. The plan looks 36 hours ahead,
sometimes 48, and works in half hours. Both costs count spare sun at what you would have sold it for.

### `hecs.set_event`

Tells HECS about a special buying price.

| Field | Needed | Meaning |
| --- | --- | --- |
| `price` | Yes | In dollars, pounds or euros for each kWh, not cents, from -5 to 50. 0 is free. Negative means you get paid. |
| `start` | | Now, if you leave it out |
| `end` | | Or give `hours` |
| `hours` | | 0.1 to 48. One hour if you give neither |

HECS remembers events when Home Assistant restarts, and forgets each one when it is over.

### `hecs.clear_events`

Forgets every special price, also those still to come. Use it when an event is cancelled or you
typed a wrong time. It has no fields.

### `hecs.charge_battery`

Fills the battery from the grid now. Needs **Control** on and an inverter that HECS can charge
with.

| Field | Meaning |
| --- | --- |
| `target` | Stop at this level, 10 to 100 percent. 100 if you leave it out. |
| `power` | In kW. As fast as allowed if you leave it out. |
| `hours` | Stop after this long in any case. 12 if you leave it out. |
| `by` | A goal time. See below. |

With `by`, nothing charges now. HECS sets a goal instead: the battery is to be at least at
`target` by that time, and the plan buys power for it only if it has to. The goal shows in
**Battery goal status**. It clears when the time passes or on `hecs.back_to_auto`. A goal may buy
power even with **Charge from the grid** off; it then buys no more than the goal needs. The action
gives an error when there is no battery or the time is not after now. A time with no time zone is
local time.

A restart of Home Assistant or a reload of HECS ends the charge. HECS leaves a notification that
says so and does not start again by itself.

For a goal every day, use **Battery goal** and **Battery goal by** on the HECS device instead.

### `hecs.charge_car`

Charges a car now at full speed. Needs **Control** on and the car plugged in.

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | Yes | The car's device in HECS |
| `target` | | Stop at this level, 20 to 100 percent. It also becomes the car's **Charge up to** level. Leave it out to keep the level it has |
| `hours` | | Charge for this long by the clock, 0.25 to 24, then go back to the mode from before |
| `kwh` | | Add this much measured energy, 1 to 200, then go back to the mode from before. Needs the car's charging power sensor |

Give `hours` or `kwh`, not both. Without either, the car stays on **Charge now**. A timed or
measured charge also ends at the target, when the car is full, unplugged or away, or when you
choose **Back to automatic** or another mode. If its end time passes while Home Assistant has been
off for more than 30 minutes, HECS may leave the charger running and tells you to check it. See
[Charge now for a time or an amount](chargers.md#charge-now-for-a-time-or-an-amount).

### `hecs.run_load`

Runs a pump, heater or other load now.

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | Yes | The load's device in HECS |
| `minutes` | | 1 to 1440. Its daily minutes if you leave it out, or an hour if it has none |

Needs **Control** on.

### `hecs.back_to_auto`

Ends everything you asked for by hand: battery charge, car charge and running loads. HECS goes
back to its plan. No fields.

### `hecs.compare_plans`

Prices your real use on each plan you added. `days` is 7 to 365, and 30 if you leave it out. The
answer has `days` and `plans`, a list with `plan`, `cost` and `comparable`, cheapest first. A plan
with live prices has `comparable: false` and no `cost` when HECS did not record its real prices.
Your own plan has no `cost` either when its demand charge is not known for all of these days; its
row then has a `note` that says so. Each row also has `battery_retimed_best_case` and
`added_by_hecs`. See
[power plans](power-plans.md#would-another-plan-be-cheaper).

### `hecs.what_if`

Replays your history with another battery or more panels. Needs at least a week of history.

| Field | Meaning |
| --- | --- |
| `battery_kwh` | Battery size to try, up to 200. Your own if you leave it out. 0 is no battery. |
| `solar_scale` | 0 to 10. 1 is your panels now, 2 is twice as many |
| `days` | 7 to 365. 30 if you leave it out. |

How to read the answer:

| Answer | What it is |
| --- | --- |
| `simulated_cost` | The cost with that battery and those panels, **if every forecast had been perfect** |
| `self_use_cost` | The cost with the same battery and panels if it only did plain self-use. This is calculated too. |
| `difference_per_year` | The gap between those two, for a year |
| `battery_kwh`, `days` | What was used |

Real life lands between the two costs. The daily charge is left out of both.

To see what a bigger battery is worth, run it twice, once with your size and once with the bigger
one, and compare the same number from each. Use as many days as you have, because a month
of summer says little about winter.

### `hecs.get_dashboard`

Gives you the [dashboard](dashboard.md) as text in `yaml`.

### `hecs.get_control_card`

Gives you the [control card](dashboard.md#the-control-card) as text in `yaml`: one card with the
mode, the reason, the switches and where the power is going.

### `hecs.get_power_flow_card`

Gives you the [power flow card](dashboard.md#power-flow-card) as text in `yaml`: a read-only card
that shows live power flows. Paste it into a **Manual** card. Keep it private, because it includes
device names and entity IDs.

### `hecs.get_report`

Returns a local report with equipment categories, forecast errors and planning
statistics. The result may identify an installation. Keep it private and use
simulated examples in public reports.

## Examples

### Tell me when HECS is ready

```yaml
alias: HECS is ready for control
triggers:
  - trigger: state
    entity_id: sensor.hecs_mode
    to: ready
actions:
  - action: notify.notify
    data:
      title: HECS has learned your house
      message: >
        It has watched for long enough and nothing is wrong. Turn on Control when you like.
mode: single
```

### When should I start the dishwasher?

```yaml
alias: Best time for the dishwasher
triggers:
  - trigger: state
    entity_id: binary_sensor.dishwasher_door
    to: "off"
    for: "00:02:00"
conditions:
  - condition: time
    after: "18:00:00"
actions:
  - action: hecs.best_time
    data:
      minutes: 150
      power: 0.8
      before: "{{ (now() + timedelta(days=1)).strftime('%Y-%m-%d 07:00:00') }}"
    response_variable: best
  - if: "{{ best.cost_if_started_now - best.cost > 0.1 }}"
    then:
      - action: notify.send_message
        target:
          entity_id: notify.my_phone
        data:
          message: >
            Start the dishwasher at {{ as_datetime(best.start).strftime('%H:%M') }}.
            It costs {{ best.cost }} then, and {{ best.cost_if_started_now }} now.
```

### Start a machine by itself at the best time

Only for machines that can be started from Home Assistant.

```yaml
alias: Start the washing machine at the best time
triggers:
  - trigger: state
    entity_id: input_boolean.washing_is_loaded
    to: "on"
actions:
  - action: hecs.best_time
    data:
      minutes: 120
      power: 1
      before: "{{ (now() + timedelta(hours=12)).strftime('%Y-%m-%d %H:%M:%S') }}"
    response_variable: best
  - delay:
      seconds: "{{ [(as_timestamp(best.start) - now().timestamp()) | int, 0] | max }}"
  - action: button.press
    target:
      entity_id: button.washing_machine_start
  - action: input_boolean.turn_off
    target:
      entity_id: input_boolean.washing_is_loaded
```

### Tell HECS about a special price

Your power company sends a message: free power on Saturday from noon to two.

```yaml
action: hecs.set_event
data:
  price: 0
  start: "2027-01-16 12:00:00"
  end: "2027-01-16 14:00:00"
```

The other way round, for a saving session in which you are paid to use less, set a high price and
the battery will be kept for it:

```yaml
action: hecs.set_event
data:
  price: 2.5
  start: "2027-01-16 17:00:00"
  hours: 1
```

### Extra cheap slots from Intelligent Octopus Go

The Octopus Energy integration from HACS has a sensor that is on while a cheap slot runs.

```yaml
alias: Tell HECS about an extra cheap slot
triggers:
  - trigger: state
    entity_id: binary_sensor.octopus_energy_intelligent_dispatching
    to: "on"
conditions:
  - condition: time
    after: "05:30:00"
    before: "23:30:00"
actions:
  - action: hecs.set_event
    data:
      price: 0.07   # your off-peak price in pounds
      hours: 0.5
```

### Do something while power is cheap

```yaml
alias: Boost the towel rail while power is cheap
triggers:
  - trigger: state
    entity_id: binary_sensor.hecs_power_is_cheap_now
    to: "on"
conditions:
  - condition: time
    after: "04:00:00"
    before: "08:00:00"
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.towel_rail
```

### Away for the weekend

```yaml
alias: Tell HECS when we are away
triggers:
  - trigger: state
    entity_id: zone.home
    to: "0"
    for: "12:00:00"
    id: away
  - trigger: numeric_state
    entity_id: zone.home
    above: 0
    id: back
actions:
  - action: select.select_option
    target:
      entity_id: select.hecs_household
    data:
      option: "{{ 'away' if trigger.id == 'away' else 'normal' }}"
```

**Away** plans for a house that uses about 60 % of normal, stops heating water and stops the air
conditioning. **Guests** plans for a quarter more. Neither changes what HECS has learned about a
normal day.

### Charge the car before a long drive

Set the car to **Ready by a set time** and raise the target. HECS finds the cheap hours.

```yaml
alias: Long drive tomorrow
triggers:
  - trigger: state
    entity_id: input_boolean.long_drive_tomorrow
    to: "on"
actions:
  - action: number.set_value
    target:
      entity_id: number.my_car_charge_up_to
    data:
      value: 100
  - action: time.set_value
    target:
      entity_id: time.my_car_ready_by
    data:
      time: "05:30:00"
  - action: select.select_option
    target:
      entity_id: select.my_car_charging_mode
    data:
      option: smart
```

### A storm is coming

You do not need an automation for this. HECS can watch for storms itself: pick **Weather
warnings** or a **Forecast for strong wind** under **Your house**. See
[storm watch](safety.md#storm-watch). You can also pick a yes/no sensor under **Your house >
Storm warning**. While either is on, HECS keeps the battery at the **Storm reserve** level, and
buys power for it if it has to. **Storm watch** is on while HECS's own watch is on.

To have the battery full by a set time, give the charge a goal time:

```yaml
alias: Full battery before the storm
triggers:
  - trigger: state
    entity_id: input_boolean.storm_tomorrow
    to: "on"
actions:
  - action: hecs.charge_battery
    data:
      target: 100
      by: "{{ (today_at('15:00') + timedelta(days=1)).isoformat() }}"
```

### When HECS steps aside

HECS sends its own message. To also turn on a light:

```yaml
alias: HECS stepped aside
triggers:
  - trigger: state
    entity_id: binary_sensor.hecs_stepped_aside
    to: "on"
actions:
  - action: light.turn_on
    target:
      entity_id: light.kitchen
```

**Stepped aside** is on while something else steers the battery. See
[safety](safety.md#when-something-else-steers-the-battery).

### Ask by voice

HECS answers five questions through Home Assistant's Assist. They only read and change nothing.

| Ask about | Example |
| --- | --- |
| What the battery is doing and why | *"Why is the battery charging?"* |
| The plan for the coming hours | *"What will the battery do tonight?"* |
| The cheapest time to run something | *"When is the cheapest time to run the dryer for two hours?"* |
| How yesterday went | *"How did the energy plan do yesterday?"* |
| The cars | *"Why is the car not charging?"* |

With an AI assistant: in **Settings > Voice assistants**, open your assistant's conversation
agent and tick **HECS energy** in the list of what it may use. The AI then picks the right
question and puts the answer in its own words.

Without an AI: the same five questions exist as intents, named `HecsExplainNow`,
`HecsPlanAhead`, `HecsCheapestTime`, `HecsReviewYesterday` and `HecsCarStatus`. Give them
sentences of your own with
[custom sentences](https://www.home-assistant.io/voice_control/custom_sentences/). The answer is
a plain sentence.

### Reading answers from 2.1.1

- The current answer reports measured battery direction in `battery_is` and net kW
  in `net_charge_kw` (positive when charging). `hecs_recommendation` describes the
  decision. Control being on does not prove the inverter followed it.
- Plan steps use `planned_battery_action` and `battery_percent_at_slot_end` in place
  of `battery_will_be` and `battery_percent_then`. `from` starts the interval and
  `slot_end` dates the forecast level. A home without a battery has no battery steps.
- The cheapest time is an unbroken interval inside the next 24 hours. The price is
  an estimate per extra kWh. An appliance drawing more than the available sun can
  cost more. Use the best-time action with the appliance power for a load estimate.
- Yesterday means the previous local calendar day. If there is no such result,
  the answer gives the last reviewed date when available.

The answers have the names you gave your cars, and go to the assistant you chose. See
[privacy](privacy.md).

## Buttons

These buttons are on the HECS device. All but **Send a test alert** are there only with a battery.
An automation can press them with `button.press`.

| Button | What it does |
| --- | --- |
| **Test the battery control** | Starts the battery test. Refused in **Watch only**. See [safety](safety.md#the-battery-test). |
| **Stop the battery test** | Ends the test and puts everything back. |
| **Try control for 24 hours** | Runs the test first if it has not passed, then turns **Control** on for one day. See [safety](safety.md#try-control-for-24-hours). |
| **End the trial now** | Ends the trial early. |
| **Take control back** | HECS steers the battery again after it stepped aside. |
| **Send a test alert** | Sends a test message to the chosen phones. See [messages](#messages). |

## Messages

HECS sends its own messages. You choose who gets them, the topics and the quiet hours in the
alerts settings. See [the wizard](wizard.md#12-alerts).

- Messages go to the phones or other notify targets you chose. With nobody chosen, they show in
  the notifications panel in Home Assistant.
- A message whose topic is off is not sent.
- The same message comes again at most every 6 hours for safety, every 3
  hours for money, and every 20 hours for battery, cars and reports. The warning about
  something big running in the evening can come again after 4 hours. Advice comes at most once a
  week.
- Messages in the quiet hours wait. When the quiet hours end they arrive as one message.
- **Urgent ones do not wait.** HECS stepping aside, a battery that does not follow HECS, a
  storm watch, a charger with no power and a car limit that could not be put back come at once.
  On a phone they are marked time-sensitive and use the *HECS urgent* channel.
- When the thing a message was about is over, HECS takes the message away.
  The messages about weak panels and about a car that will be short can stay until you swipe them
  away. In a house where nobody ever chose topics, HECS cannot take a message away, so you have
  to do it yourself.
- **Send a test alert** works in **Watch only** too. It ignores topics and quiet hours.
  With no phone chosen, it shows in the notifications panel. If a chosen phone cannot be reached,
  a message in Home Assistant names it.

A house set up before topics existed keeps its old list of alerts, and its messages look as they
did before.

## Good to know

- The **Plan and reason** sensor has the whole plan in its attributes: `plan` is a list
  with the time, the action, the battery level, solar, house, cars and loads, grid and price for
  each half hour. Use it for your own cards.
- Do not write an automation that moves the battery while **Control** is on. Ask HECS with
  `hecs.charge_battery` instead.
