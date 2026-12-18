# Changelog

Versions follow [semantic versioning](https://semver.org). The newest is first.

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
