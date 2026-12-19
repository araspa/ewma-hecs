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

## What is on it

| Part | What you see |
| --- | --- |
| **Plan** | What HECS is doing and why, any problem that needs you, one line on how yesterday went, and a picture of the day ahead |
| **Now** | The mode, Control, what the battery is doing, the price now and when it changes, the house, spare sun, sun still to come, what is spare in the battery, and when the battery runs low |
| **Where the power is going** | Sun to house, sun to battery, sun to grid, battery to house, battery to grid, grid to house and grid to battery, in kW. Only the flows carrying power right now are shown |
| **Money** | Cost and savings today and this month, and **Missed this month**: what perfect forecasts would still have saved |
| **Choices** | Household, grid charging, export, reserves, charge now and back to automatic |
| **Each car** | Status, mode, target, ready-by time, charge now |
| **Each load** | Status, mode, minutes today, run now |
| **Each appliance** | Running or not, cost and energy of the last run |
| **How well it knows the house** | Trust, health, forecast errors, real battery size and losses, the plan score, the missed saving and the review of yesterday, and the AI second opinion if you set one up |

Entities that you have turned off are left out. So is a tile with nothing to say yet: the time the
battery runs low when it will not run low, or a forecast error before HECS has measured one.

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
| **The top lines** | The mode (learning, ready or in control), how many days are left, what HECS is doing and why, any problem that needs you, and one line on how yesterday went |
| **Control** | Control, charge from the grid, sell from the battery, household, the reserves, and two buttons: charge the battery now, and back to automatic. There is no switch in the heading, so one tap never turns everything on |
| **Where the power is going** | The flows carrying power right now, in kW |
| **Now** | What the battery is doing, the price and when it changes, spare sun, spare in the battery, and when the battery runs low |
| **Each car** | Status, mode, target, ready-by time, charge now |
| **Each load** | Status, the advice for air conditioning, minutes today, mode, run now |

It is worked out from your house. A house with no battery has no battery rows and no battery
flows. A house with no solar has no sun rows. No cars, no car block. A pool pump that only has an
energy meter shows its status and minutes, without a mode or a button, because HECS cannot switch
it.

A problem shows in Home Assistant's own yellow warning box, titled **Needs you**, and only while
there is one. Rows with nothing to say stay hidden: a flow carrying no power, or a number HECS
does not know yet. Two rows use a shorter name on the card so they fit on a small phone:
**Reserve** for the battery reserve, and **Advice** for the air conditioning advice.

Run the action again after you add a car or a load.

## The plan picture

The picture is an image entity called **Plan**, so it works in any picture card and in
notifications. It shows the battery level with what the battery will do, the price, and the sun beside what the
house, cars and loads will use.

## Build your own

Every number is an ordinary entity, so any card works. Useful ones to start with:

| Entity | Use it for |
| --- | --- |
| **What is happening and why** | A markdown card: `{{ states('sensor.hecs_what_is_happening_and_why') }}` |
| **Plan** | A picture entity card |
| **Cost today** and **Saved today** | Tiles |
| **Power is cheap now** | A coloured tile or a light in the kitchen |
| **Battery runs low at** | A tile. It is unknown when the battery lasts, which is good news. The battery reaching its reserve while power is at its cheapest does not count: on a time of use plan that is the plan buying cheap power on purpose. |
| **Review of yesterday** | A markdown card. One sentence on how the plan did, with the AI's note in its attributes if you use one. Only with a home battery, like the plan score. |
| **Plan score yesterday** | A gauge from 0 to 100 |
| **Mode** | *Learning*, *Ready for control* or *In control*. Its attributes say how many days are left. |
| **Spare in the battery** | What the battery holds beyond what the plan needs before it can fill again, in kWh |
| **Sun to house**, **Battery to house** and the other flows | Tiles or a glance card. They always add up to your meters. |

The **What is happening and why** sensor also carries the plan itself as a list. A markdown card can show the next few
steps:

```yaml
type: markdown
title: Next steps
content: >
  {% for s in state_attr('sensor.hecs_what_is_happening_and_why', 'plan')[:8] %}
  - **{{ as_datetime(s.start).strftime('%H:%M') }}** {{ s.action }}, battery {{ s.battery }} %
  {% endfor %}
```

For moving energy lines between sun, battery, house and grid, use Home Assistant's own energy
cards or the popular *Power Flow Card Plus* from HACS beside these. The flow sensors above give
them the numbers.

> **Your entity ids may be different.** Pick them from the list in the card editor. If you already
> had something called HECS, Home Assistant adds a number.
