# Dashboard

HECS writes a dashboard for you, with only the devices you have. It uses the cards that come with
Home Assistant, so there is nothing else to install.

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
| **Plan** | One sentence that says what HECS is doing and why, and a picture of the day ahead |
| **Now** | Control, what the battery is doing, the price now and when it changes, the house, spare sun, sun still to come, and when the battery runs low |
| **Money** | Cost and savings today and this month, and what perfect forecasts would still have saved |
| **Choices** | Household, grid charging, export, reserves, charge now and back to automatic |
| **Each car** | Status, mode, target, ready-by time, charge now |
| **Each load** | Status, mode, minutes today, run now |
| **Each appliance** | Running or not, cost and energy of the last run |
| **How well it knows the house** | Trust, health, forecast errors, real battery size and losses |

Entities that you have turned off are left out.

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
| **Battery runs low at** | A tile. It is unknown when the battery lasts, which is good news. |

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
cards or the popular *Power Flow Card Plus* from HACS beside these.

> **Your entity ids may be different.** Pick them from the list in the card editor. If you already
> had something called HECS, Home Assistant adds a number.
