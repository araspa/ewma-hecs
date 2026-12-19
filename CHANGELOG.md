# Changelog

Versions follow [semantic versioning](https://semver.org). The newest is first.

## 1.4.0

Asked for: weekends use power differently, so learn every day of the week.

- **Seven days, not two.** HECS learns a pattern for each day of the week, beside the pooled
  workday and weekend patterns. A day seen only a few times is mixed with the pooled pattern, so
  a new house is sensible from the first week. A public holiday on a weekday counts as a Sunday.
  What was learned before 1.4.0 is kept and carries on until each day has been seen.
- **Today so far, only if it helps.** HECS can scale the rest of today by how the house has run
  since midnight. It tries this on every finished day first, and switches it on only once it has
  beaten the plain forecast on your house over at least a week.
- **Load forecast against a simple guess.** `load_vs_simple_guess` scores the forecast against
  "the same as this day last week".
- **Export limit from a sensor**, for networks with flexible exports. HECS uses the lower of the
  sensor and the fixed limit.
- **Backup time left**: the hours the battery would carry the house at the use right now.
- New attributes on **Trust in the forecasts**: `days_by_weekday`, `today_so_far_on`,
  `today_so_far_ratio` and `load_vs_simple_guess`.
- Docs: Victoria's free midday offer is the *Midday Power Saver*; a warning for Sigenergy
  owners in a virtual power plant; the list of what HECS does not do yet now names daily limits
  on free power, demand charges, solar clipping, charging that slows near full and one-off
  changes for a single half hour. The ideas came from reading Predbat, EMHASS, HAEO, evcc,
  PowerSync and the Australian tariff projects again.

## 1.3.0

Asked for by people on Amber and Sigenergy.

- **Amber's 5-minute prices.** HECS asks Amber's integration for prices every minute, uses
  Amber's own *advanced* forecast where there is one, reads the price now from the current price
  sensor, and averages the 5-minute prices inside each half hour of the plan by time. A short
  spike no longer prices a whole half hour.
- **Amber's demand window.** While it is on, HECS does not charge the battery from the grid or
  hold it. A charge you asked for still runs.
- **Pick your company in the wizard.** Amber Electric, Agile Octopus, Tibber and Nord Pool fill in
  their own price sensors when their integration is installed.
- **Watch only (monitoring mode)**, under *Your house*. HECS measures, learns, plans and scores,
  and never takes control. The **Mode** sensor says *Watching only*. Use it beside Amber
  SmartShift or the battery's own app.
- **Scores split by who ran the battery.** The **Plan score yesterday** sensor has
  `score_when_hecs_ran` and `score_when_others_ran`, each with its count of days.
- **Which plan is cheapest for this house.** Checked plans sold where the house is are compared
  without being added: the three Synergy plans for houses on Perth time. With a battery, each plan
  also shows `battery_retimed_best_case`, the cost with the battery timed for that plan's prices.
- **Sigenergy and Amber SmartShift.** The guides say that remote EMS for Home Assistant turns
  SmartShift off, and how to choose one.
- None of this has run on a real Amber account or a real Sigenergy battery yet. It is tested
  against Home Assistant with simulated Amber sensors.

## 1.2.1

A review of everything you see and press, from the first setup screen to the guides. The full
review, with before and after pictures, is in [docs/ux-review](docs/ux-review/progress.md).

- **Problems show in Home Assistant's own warning box**, titled **Needs you**, and only while
  there is one. Ticks and warning signs drawn with emoji are gone from every screen.
- **Less noise on the card and the dashboard.** A flow carrying no power is hidden, and so is a
  number HECS does not know yet.
- **No one-tap surprises.** The control card has no switch in its heading, and tapping the icon
  on a switch or button tile no longer turns it on or presses it. Tap the tile instead.
- **The two buttons moved** into the Control block, next to the switches they belong with.
- **Fits a small phone.** Shorter status words, and the card says **Reserve** and **Advice**
  where the full names were cut off. The entities keep their full names.
- **Clearer numbers.** Prices show three decimals (0.100, not 0.1), and the setup summary says
  "52c per kWh". **Missed savings** is now **Missed this month**, and **Missed saving
  yesterday** is now **Missed yesterday**.
- **Yesterday's review is written after a restart** that missed the end of the day.
- **The inverter repair** now says to turn off the Control switch.
- New tests for the setup errors that had none, the appliance edit screen, every number's unit,
  and the plain-words rules from [unslop](https://github.com/heydamir/unslop) (CC BY 4.0).
- `python dev/ux_check.py` checks that the review still covers every part of HECS.

## 1.2.0

- **Three days, not one.** The plan now weighs a poor day, the expected day and a good day, and
  picks what is cheapest across all three. It replaces planning for one worse-than-normal day.
  On six kinds of pretend house it was never worse and usually a little better.
- **Hindsight.** Every night HECS plans the finished day again with the sun and use that really
  came. New sensors: **Plan score yesterday**, **Missed saving yesterday** and **Review of
  yesterday**. Whether the days ran short or bought too much now decides how careful the next
  plans are.
- **More for an AI to do, none of it at the controls.** The optional AI now writes a short note
  on each finished day, can read your power plan from a pasted bill, and can see tomorrow's
  calendar if you pick one. A new switch, off at first, lets its guess move tomorrow's forecast
  by up to a fifth, only after 10 scored days and only while it beats the forecast made here.
- **Ask by voice.** Five questions for Assist: why the battery does what it does, the plan
  ahead, the cheapest time to run something, how yesterday went, and the cars. They only read.
- **The home battery can charge a car.** Off for each car until you turn it on. At most 3 kW,
  one car at a time, and only energy the plan does not need before the sun is back.
- **The car's battery is measured** from its own charges, and HECS tells you when the car's
  power sensor and the house meters disagree.
- **Smoke and gas alarms.** Choose alarm sensors, and HECS stops the air conditioning it started
  and starts none while one is on.
- **An empty house on spare sun.** An air conditioner can be allowed to run when nobody is home,
  only on sun that would be sold and once the battery is full.
- **Two more car alerts**: sun is being sold while the car sits unplugged, and a car in solar
  mode with no spare sun in the forecast before tomorrow night.
- **Old readings are not trusted.** An outdoor temperature that stopped reporting six hours ago
  is replaced by the forecast, and Health says so.
- **An anonymous report.** The action `hecs.get_report` gives a short text for issues, with no
  names, entities, places or money.
- Fixed: a fault in one end-of-day job could stop the update that followed it.

## 1.1.0

- **Learning mode.** HECS starts in learning mode. A new **Mode** sensor counts down 7 learned
  days and 3 days of watching, then says *Ready for control*. The countdown is advice and
  locks nothing.
- **A control card.** The new action `hecs.get_control_card` writes one card for any
  dashboard: the mode, the reason, every switch, each car and each load. It is built from
  what your house has.
- **Where the power is going.** Seven new sensors: sun to house, battery and grid, battery to
  house and grid, grid to house and battery. Only the ones your house can have are made.
- **Loads with only an energy meter.** A pool pump or air conditioner without a smart switch
  can now be added. HECS watches it, counts its minutes and says when it is a good time to
  run it.
- **Spare in the battery.** A new sensor, and a new rule: HECS no longer buys power to cool or
  heat the house early when the battery can carry the air conditioning through the dear
  hours.
- **Weather.** In Australia the wizard points to the Bureau of Meteorology integration. A
  weather entity that only gives a word for the sky now gives a rough figure for the sun on
  the house, and it stands in when Open-Meteo does not answer.
- **Every house type is tested.** Ten kinds of house, from solar with a battery to a grid
  meter alone, each get only the entities, dashboard and control card that fit them.
- Clearer reasons: *learning mode, control is off* and *no inverter control* are now told
  apart.
- The guides say what EWMA and HECS stand for, and cover BYD batteries, BYD cars and Tessie.

## 1.0.0

First public release.

- A setup wizard that asks about your meters, battery, inverter, panels, power plan,
  house and alerts, and fills in what it can find by itself.
- Finds and connects to SolaX, iStore, Huawei, Fronius, Sungrow, Sigenergy, Victron,
  GoodWe, SolarEdge and SMA inverters on your home network, without another integration.
- Works with more than a dozen brands through integrations that you already have, and with
  any other through your own actions.
- A half-hour plan for the next day and a half that decides when to charge, hold, sell
  or simply use the battery.
- Learning: how much your house uses, how well your panels do, how big your battery
  really is, and how fast your house warms up and cools down.
- Spare sun goes to the battery, then cars, then pool pumps, hot water and air-con.
- Comparison with other power plans, what appliances cost, and what the battery saved.
- Watch-only until you turn control on. The battery goes back to normal when Home
  Assistant stops or the integration is removed.
