# Everything HECS does

This is the long list, up to date with version 2.3.0. Almost all of it is optional. Most homes use a
handful of these and never open the rest.

[Save money](#save-money) ·
[Protect the battery and the house](#protect-the-battery-and-the-house) ·
[Cars](#cars) ·
[Spare sun and loads](#spare-sun-and-loads) ·
[Understand your power](#understand-your-power) ·
[When something looks wrong](#when-something-looks-wrong)

## Save money

- **A 36-hour plan, every five minutes.** It buys only what the sun will not cover, as late in
  the cheap window as is safe, so a sunny surprise can still do it for free.
- **A small surplus on purpose.** HECS keeps at least 5% of the battery as a safety margin on top of
  your reserve. The margin grows after a night that ran short, up to 35%, and shrinks slowly after
  calm ones. A little too much costs less than buying the shortfall at the dear price.
- **It knows your week.** It learns your use for each of the seven days. Public holidays run like a
  Sunday.
- **It learns how far to trust the sun forecast.** It keeps a careful figure that the real sun beats
  on about four days in five, and plans on more or less sun as that figure moves.
- **A battery goal by a time.** "At least 80% by 17:00, every day", or once for a single day.
  If the goal is out of reach, it says how close it will get.
- **Peak protection.** Off at first. It looks at your own high-use evenings over the last two weeks
  and asks how much extra is worth carrying into the dear hours.
  [How it is worked out](energy-model.md#optional-peak-protection).
- **A check before cheap power ends.** HECS works out what happens if the sun falls short, and the plan
  shows the battery target, the level it expects and any gap.
- **Daily limits on free or cheap power.** For a plan with, say, 24 free kWh a day and a price
  after that. The plan shares the limit between the house, the battery and the cars, and the cost
  uses the price after the limit once it is gone.
- **Prices that change every 5 or 15 minutes.** Turn on **Plan in the steps of my price** and the
  battery plan follows each price. Without it, HECS uses the average of the half hour. Appliances
  still run for at least half an hour.
- **Costs from the meter's own counters.** Under **Configure**, next to your grid power sensor, choose
  the sensors that count the energy you bought and sold. Costs then come closer to your bill. A meter
  with a total for each rate can have several.
- **Negative prices.** Choose the **Setting that limits selling** and turn on **Stop selling when
  the price to sell is below zero**. With **Control** on, HECS then sets your inverter's export
  limit to zero when selling costs money, checks for two minutes that the selling really stopped,
  and puts your own value back when the price recovers. The house and battery still use all the sun.
- **Demand charges.** If your network charges for your highest half hour in a window, HECS
  keeps buying low in that window, uses the battery to cover whole half hours of it, and
  pauses cars on cheap or spare-sun charging, and flexible loads, when a half hour is heading
  for a new high.
- **Find my plan (Australia).** In the set-up, choose **Find my plan in the published plans
  (Australia)**. Pick your retailer, type your postcode and choose your plan from
  the published plan data. The form comes back filled in for you to check. Your postcode stays
  on your device: HECS downloads the retailer's whole list and filters it at home.
- **Find my plan in Western Australia.** On Perth time you get three Synergy plans to pick from,
  with their prices filled in. HECS compares them on your own use once it has recorded every hour
  of one day, from midnight to midnight. The **Cheapest power plan** sensor and the **Costs** tab
  show the result. If your power comes from another company, as in parts of regional Western
  Australia, type your own prices. See [the Synergy plans](power-plans.md#western-australia-synergy).
- **A stale price is not acted on.** If a live price feed stops updating, HECS plans on your
  normal rates and says so. It will not react to a "negative" or "spike" price that is hours
  old.

## Protect the battery and the house

- **Self-test before control.** It checks on your own meters that the battery holds, charges and
  sells when asked, then puts it back to normal. A restart in the middle still puts it back.
- **24-hour trial.** Control for one day, then it lets go by itself and reports.
- **Steps aside when something else steers.** If an automation, the inverter's own schedule or
  a power company's app charges the battery from the grid, or sells from it, for ten minutes, or the
  battery ignores HECS again and again, HECS goes back to watching for 24 hours and tells you why.
  One button takes control back.
- **It learns how the battery slows near full.** Most batteries take less power as they fill.
  HECS measures that curve on your battery, so the plan does not count on power the battery
  will refuse, and the car does not wait for a battery that has stopped taking the sun.
- **It measures the real size and losses.** [Battery calibration](battery-calibration.md) uses long
  charges and discharges, and your own figures stay in use until enough of them agree.
- **Storm watch.** Pick the warning sensors from your weather service and, if you like, a
  forecast. When a warning names a storm or the forecast shows strong gusts, HECS keeps the
  storm reserve until an hour after the warning ends.
- **Grid-off sensor.** Tell HECS which sensor says the grid is down. It then starts no car or
  appliance until the grid is back, and stops car charging it started. This is
  [not backup protection](safety.md#grid-outage-sensor).
- **Bad readings are thrown out.** One reading of 60 kW from a 5 kW house, or a battery level
  that drops to 0 for one read, does not swing a plan or teach HECS something false.
- **A dead source is named.** A meter that has not reported for 15 minutes counts as unknown,
  and HECS tells you which one. It never takes silence to mean everything is fine.
- **If it cannot see, it lets go.** The battery goes back to the inverter's own self-use mode.
- **It keeps your reserve** and knows your main breaker. Car and battery charging stay under the
  limit you give it. That is a convenience, and your breakers are still the protection.

## Cars

[See the charging history and controls](images/cars.png)

Give each car its own **Where the car is** and **Plugged in** sensors.
HECS needs fresh confirmation of both before starting a charge. If the vehicle
is away or its location is uncertain, HECS sends no commands, even a stop.
Check both readings in **Watch only** before enabling control.

Choose a mode on the car's tile or use **All cars** to set a shared mode.

| Mode | What it means |
| --- | --- |
| **Spare sun only** | Uses spare solar by default. You can separately allow partial grid support or battery top-ups. |
| **Spare sun and cheap power** | Spare sun all day, plus the cheapest hours on your plan, up to the grid limit you set. |
| **Ready by a set time** | HECS books low-cost hours to aim for your departure target. |
| **Charge now** | Requests charging regardless of price. You can give it an end, in hours or kWh. Home, plug, charger and site limits still apply. |
| **Off** | HECS leaves the car alone. |

- **A Cars page.** One page with every car, its mode, its target as a slider, a
  12-hour graph of its level and power, and who gets the spare sun first. With two or more cars,
  **All cars** buttons set every car to one mode at once. Charge now asks before it starts.
- **Charge now for a time or an amount.** Pick 1 to 6 hours, or 10, 20, 30 or 40 kWh, and the car goes
  back to its usual mode afterwards. An amount needs the car's charging power sensor.
- **Two limits per car.** Fill from the grid up to one level, and from the sun up to a higher
  one. Cheap power gets you to 60%, free sun takes it to 90%.
- **Start on part sun.** Let a car start when the sun covers, say, half of its lowest charge
  speed, with the grid giving the rest.
- **Fewer stops on a cloudy day.** After clouds have stopped a car twice within an hour, HECS waits
  20 minutes before it starts again, not 10.
- **Ready for when you usually leave.** HECS learns the time each car usually leaves in the
  morning on each day of the week and can plan for an earlier finish.
- **Optional battery top-ups.** In **Cars**, turn on **Top up before morning solar**
  or **Evening battery top-up** for each eligible car. Both start off. HECS checks
  the household reserve and the forecast solar refill before offering energy.
  [See the time windows and conditions](chargers.md#evening-battery-top-up).
- **Manual sessions.** Automatic modes leave a charge you started alone. Charge now
  explicitly asks HECS to manage it.
- **The car's own charge limit.** If the car stops itself at its own limit, HECS can raise it
  while the car is plugged in at home. Restoring the earlier setting requires confirmed
  home location and an unchanged limit.
- **Cars that charge on their own timer.** For a car Home Assistant cannot start or stop, HECS
  can write the first continuous booking into its timer. Manual timer edits pause scheduling.
- **A level that does not freeze.** When a car stops reporting its level while it charges,
  HECS carries the level on from the energy that went in, and marks it as estimated.
- **Each charge split three ways.** How much came from the sun, the battery and the grid, and
  what a kWh in the car really cost.
- **What each phase is doing.** With a current sensor on each line, the
  [phase monitor](chargers.md#phase-monitoring) shows a busy line that the grid total hides, and can
  suggest which one your car is on.
- **A limit for each phase.** Off until you turn it on, and not yet tested in a real three-phase
  home. HECS lowers or pauses a car it charges when a phase is over your
  [limit](chargers.md#phase-limit). It is not a safety device. The breaker is.
- **Shared power budget.** HECS accounts for pending starts when planning car, battery
  and appliance loads. Keep the charger's own electrical protections in place.

## Spare sun and loads

![How spare sun is shared out](images/spare-sun.svg)

- **You choose who gets the spare sun.** The usual order: the home battery first, then a gentle
  handover to the cars as the battery nears full, then everything else. Put your house in a
  different order under [Who gets the spare sun](wizard.md#who-gets-the-spare-sun).
- **Hot water on spare sun.** While the tank runs on spare sun, HECS can raise its set
  temperature by an amount you choose (10 °C, for example), up to 75 °C, and put your setting
  back after. The tank stores the sun as heat.
- **Pool hours by water temperature.** With a water temperature sensor, the pump runs longer
  in warm weather and shorter in cold, between half and twice your daily time.
- **Air conditioning that cools early on spare sun**, and stops while a smoke or gas alarm you
  chose is on. It uses what HECS has learned about how fast [your house warms up](physics.md).
- **Rooms.** [Room forecasts](room-forecasts.md) predict each temperature and show how well the
  prediction does against guessing that nothing will change.
- **A comfortable room while people are home.** Give an air conditioner its own
  [temperature and fan speed](loads.md#air-conditioning) for while somebody is home. Both are empty
  at first.
- **Watch and advise.** Pool pumps and air conditioners with only an energy meter are watched, and
  you get the advice without the switching.

## Understand your power

![The plan for the next 36 hours](images/plan.png)

- **What it is doing and why**, in one sentence, all the time.
- **Your top three savings.** Each finding is plain arithmetic on your own meter history, with a
  yearly dollar figure and one thing to do about it. For example: the car charged on dear
  power, sun was sold and bought back the same evening, or the battery sat unused while the
  house bought at peak. No AI is involved.
- **The always-on load.** What the house draws when nobody is using anything, and what that
  costs over a year. You get at most one alert a week if it rises, because a fridge on its way out or
  a heater left on can show up there first. Air conditioning
  that runs every night counts in this figure too. When HECS knows the temperature outside, it
  compares both periods at the same temperature, so a cold week is not taken for a fault.
- **Heating and cooling without a meter.** After 40 days HECS can say what use that follows the
  weather cost. [What it counts](how-it-learns.md#heating-and-cooling-without-a-meter).
- **Sun lost today.** How many kWh of sun will be thrown away today because selling
  is limited or stopped, and when, so you can run something then.
- **What a stored kWh is worth right now**, worked out from the plan ahead.
- **Replay last month on day one.** With a home battery, see what the plan could have saved on
  your own history. This one has hindsight, so read it as an upper limit.
- **A fair test run before you hand over.** In **Watch only**, HECS plays its own live decisions
  against each real day and shows what it would have paid next to what you paid. It has no
  hindsight here: a day the forecast got wrong counts against it.
- **A score for each day.** How much of the possible saving the day really won, from 0 to 100, and
  the main reason for the rest.
- **Cost today and this month**, what the solar and battery saved, and what you paid above the
  cheapest price of each day. "Would another plan be cheaper?" is answered from your own
  history, for the plans you add and, in Perth, the three Synergy plans.
- **Paid off.** Type what the solar and the battery cost in **Configure > What solar and battery
  cost**, one price for each or one for both. HECS shows the share paid off, what is left and about
  which month the rest is saved. Only energy money counts, not wear or loan interest. No month is
  named before 90 days are measured. [How it is worked out](maths-and-physics.md#paid-off).
- **This year and last.** Energy bought, sold and used, solar made and money, on the days both
  years measured. With enough history, a range for the rest of the year.
  [How it is worked out](maths-and-physics.md#this-year-and-last).
- **How far out a live price forecast is.** On a live plan, HECS records the error 1, 3, 6, 12 and 24
  hours ahead. The **Price forecast error** sensor is off until you enable it.
- **Energy, Cars and a compact control card**, with a standard Home Assistant layout
  available as a fallback. See [the dashboard guide](dashboard.md).
- **A second forecast from an AI**, if you want one. It is off at first, starts by only comparing,
  and its estimated fees are counted. [How it is scored](ai-comparison.md).

## When something looks wrong

- **Support report.** Under **Help and diagnostics**, an administrator can prepare a report with recent
  decisions, warnings and meter history. It stays on your device unless you share it.
  [How to read it](troubleshooting.md#report-a-problem).
- **Replay a plan.** The report holds what the last plan was made from. A developer can plan it again
  on another computer, without your Home Assistant.
- **Health** says in one line whether everything is reporting, and names what is not.
- **A sensor that stands still** is named too, when something else shows that it had to change.
  [When it warns](troubleshooting.md#a-sensor-shows-the-same-number-for-hours).

What HECS does not do is on the [front page](../README.md#what-it-will-not-do).
