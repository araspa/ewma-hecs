# Changelog

Versions follow [semantic versioning](https://semver.org). The newest is first.

## Next

- **Air conditioning with people at home.** Two new settings for each air conditioner, both empty
  at first: a [temperature and a fan speed](docs/loads.md#air-conditioning) for while somebody is
  home. Nothing changes until you fill one in.
- **A sensor that stands still is now noticed.** Until now HECS warned when a sensor stopped
  reporting, but not when it kept reporting the same number. Health and your phone now name a power
  meter, the battery level or the outside temperature that looks stuck, when something else shows
  that it had to change. [When it warns](docs/troubleshooting.md#a-sensor-shows-the-same-number-for-hours).
  It is a warning only: planning and control are the same as before.
- **Paid off.** Type what the solar and the battery cost in **Configure > What solar and battery
  cost**, and HECS shows how much has been saved, what is left and about which month it is paid off.
  Nothing changes until you fill in a cost.
- **This year and last.** A new sensor compares energy bought, sold, used, solar made and money on
  the days both years measured, and gives a range for the rest of the year once there is enough
  history.
- **Fixed: "The battery level rises when the meter says it is emptying" stayed after the direction was
  flipped.** Hours saved before the flip still had charging and discharging swapped. HECS now finds
  them by the battery level, turns them round, and learns the house again from the corrected hours.
  There is nothing to reset. The warning goes after a few hours of battery use.
- **Fixed: a confidence score that stayed at 0%.** A car or a switched load without a power reading
  could keep a whole day from being learned. HECS now learns the hours it does know, from 12 a day.
  When a day still teaches nothing, the **Learning** card and the **Forecast confidence score** sensor
  say why. [What to do](docs/troubleshooting.md#the-forecast-confidence-score-stays-at-0).
- **A cold night is no longer taken for something left on.** When HECS knows the temperature outside,
  the always-on warning compares both periods at the same temperature. It waits when it has not seen
  such weather before. [How it works](docs/how-it-learns.md#always-on-use).
- **Heating and cooling without a meter.** After 40 days HECS looks for use that grows as it gets
  colder or hotter outside, and **Top saving** says what it cost.
  [What it counts](docs/how-it-learns.md#heating-and-cooling-without-a-meter).
- HECS now keeps one line of totals for each past day, for longer than the hours.
- New, off until you turn it on, and not yet tested in a real three-phase home: a
  [phase limit](docs/chargers.md#phase-limit). When one phase is over your limit, HECS lowers or
  pauses a car that it charges, and lets it go up again when there is room. It is not a safety
  device. The breaker is.

## Since 2.2.1

The guides only. HECS itself is the same, so there is nothing to install.

- The front page is shorter. It now says who builds HECS, how it is built and what has not been
  proven yet. The long list of features has [its own page](docs/features.md).
- [Maths and physics](docs/maths-and-physics.md) now says why each sum has the shape it has: why an
  average should forget, where the battery's square roots come from, why the plan is worked out
  backwards, and how the meter counters and shorter price steps of 2.2.0 fit in.
- Every guide was read again beside the code. Figures and names that had fallen behind are fixed.
- Each test file is named after what it tests.
- First battery test on a real inverter: a Fronius GEN24 held and charged when asked. Selling was not
  tried, and the inverter dropped off the network for some minutes right after the test.
  [What happened](docs/inverters.md#fronius-gen24-the-first-real-test).

## 2.2.1

- The buttons that open HECS in your own Home Assistant are back on the front page: get it, add
  it, and open it once it is set up.
- Nothing in how HECS plans or controls has changed.

## 2.2.0

### A small surplus, always

HECS now keeps at least 5% of the battery as a safety margin. Before, a new or very quiet
home could start with none. A little too much costs less than buying the shortfall at the
dear price. The margin still grows by itself, up to 35%, after a night that ran short.

### Fixed: "Configuration error" on a slow connection

The HECS pages could show a red **Configuration error** card when opened from outside the
house or over a slow connection, while they worked at home. Home Assistant gives every card
a value with the same name HECS used for its own. Reload the page once after the update.

### Costs from the meter's own counters

Under **Configure**, next to your grid power sensor, you can choose the sensors that count
the energy you bought and sold. HECS then takes the day's energy from the meter instead of
adding up power readings, so costs come closer to your bill.

- A meter with one total for each rate can have several sensors.
- Leave both empty and nothing changes.

### Prices that change every 5 or 15 minutes

**Plan in the steps of my price** makes the battery plan follow each price instead of the
average of the half hour. It is off until you turn it on. Appliances still run for at least
half an hour.

## 2.1.14

### Charge a car for two hours, or add 20 kWh

Each car HECS can start has a new **Charge now for** control on the **Cars** page. Pick
1 to 6 hours, or 10, 20, 30 or 40 kWh. The `hecs.charge_car` action takes `hours` or
`kwh`, not both.

- Hours are clock time from the moment you ask. Energy is measured by the car's charging
  power sensor, so a car without one has no energy choices.
- It also ends at the target, when the car is full, unplugged or away, and on **Back to
  automatic** or another mode. The car then goes back to the mode it had before.
- The status shows the end time or the kWh left. A restart keeps both.
- If the end passes while Home Assistant is off for more than half an hour, HECS may not
  be able to stop the car. It then tells you to check.

### Daily limits on free or cheap power

A buying price period can have a daily limit in kWh and a price after it. Leave it empty
for no limit.

- The plan keeps the house, the battery, cars and appliances inside the limit when that
  costs less.
- Costs, savings and plan comparisons use the limit. The buy price changes once the limit
  is used, and its sensor shows the kWh used and left today.
- If part of the period was not measured, HECS assumes some of the limit is used and says so.
- The end time in a cheap power alert and the yearly rate of a plan still use the price
  before the limit. The alert that cheap power has ended follows the limit.
- It is not for live prices or for selling.

### Say when the grid is off

Choose a sensor in **Configure > Your house**, and the state that means the grid is off.

- While it is off, HECS starts no car or appliance and stops car charging it started itself.
- **Charge now** waits. Anything somebody else started is left alone. Orders to the home
  battery do not change.
- This is not backup protection. See [Safety](https://github.com/araspa/ewma-hecs/blob/v2.1.14/docs/safety.md#grid-outage-sensor).

### How far out the live price forecast is

On a live plan, HECS records the forecast error 1, 3, 6, 12 and 24 hours ahead. It changes
no decision. The new **Price forecast error** sensor is off until you enable it.

### Replay a plan, and add your inverter

- The support report and the diagnostics download now hold what the last plan was made from,
  with numbers for cars and loads and made-up dates. `dev/replay_diagnostics.py` plans it
  again on any computer, without Home Assistant.
- The file now also holds the hours ahead: expected use, sun, prices and battery level. Keep
  it private.
- [Inverters and batteries](https://github.com/araspa/ewma-hecs/blob/v2.1.14/docs/inverters.md#what-has-been-tested-on-real-equipment)
  lists each connection and what has been proven on real equipment. So far nothing is
  confirmed there. A small `battery_test` part of the report is safe to post, and there is a
  new form for your result.

### Fixed

- Old **Grid limit** entries are removed for cars HECS can only watch.

Everything new is off until you use it. Existing installations keep their settings, and a plan
without a daily limit is worked out as before.

## 2.1.13

### See what each phase is doing

Open **Configure > Phase monitoring** to add grid current sensors. Review
any matches from your grid meter. Add voltage and signed power if available.
Open **Cars** or **Energy > Devices** for the new phase monitor. A quiet grid
total can hide a busy line.

- Set the number of phases your car draws on. A single-phase car can use one
  line of a three-phase supply. If you know which one, select it in the car
  settings. Otherwise leave it unknown.
- With independent meters, HECS can suggest a line after three consistent,
  isolated home charging starts. Confirm it against the installation before
  choosing it. A suggestion never changes your settings.
- Compare measured charging power with the configured minimum. See typical
  delivered power after consistent readings and a pause suggestion after
  repeated short runs. Missing or stale readings stay unknown.
- Watch only uses the configured minimum for a car with no charger controls.
  On/off chargers still budget full current. Fixed the support preview
  conflicting with Home Assistant's dashboard preview flag.
- Repeated home updates from a vehicle tracker no longer make a fresh plug
  reading look older than the visit. A trip, location gap or loss of
  confirmation still requires fresh evidence on return.
- The private support download now includes a numerical phase snapshot when
  configured. It omits car names, sensor identifiers and free text.

Monitoring is optional. It does not switch phases, enforce breaker limits,
change charging commands or transfer control. Existing installations keep
their settings. See the [phase guide](https://github.com/araspa/ewma-hecs/blob/v2.1.13/docs/chargers.md#phase-monitoring).

## 2.1.12

### A private support report

Open the HECS tab as an administrator. Expand **Help and diagnostics**, then
choose **Prepare support report**. Review the preview and use **Download JSON**
or copy the text. The report stays on your device unless you share it.

- Match recent HECS warnings to a module and source line. Check decision
  changes, meter availability, units, relative ages, the next plan slots and
  coverage for the last 24 finished hours.
- HECS leaves names, locations, credentials and raw messages out of the
  support file. Energy use and rates can still be sensitive. Keep the file
  out of public issues. The recent log resets on reload.

### Charging and cards

- With a cable sensor but no power meter, HECS needs a reliable charging
  status or on/off switch reading before starting. An unknown or restored
  switch alone cannot authorise a start.
- Watch only respects the car target and grid limit in its suggestions.
  The power flow waits for confirmation before attributing a changed car
  reading to the home.
- The cards fall back to a standard style element when the browser cannot
  apply a shared style sheet. Refresh open dashboards after updating.

### Energy and time

- One-off price events use elapsed time even when clocks change. Recurring
  tariff windows keep their local wall-clock schedule.
- Corrected how events line up with the hourly ledger in fractional-hour
  time zones. Invalid saved readings and events no longer count as evidence.

[How to report a problem privately](https://github.com/araspa/ewma-hecs/blob/v2.1.12/docs/troubleshooting.md#report-a-problem)

## 2.1.11

### Read this before you update

- HECS now asks Open-Meteo for its built-in sun forecast only if you agree. A
  home without solar that wants it must turn on **Use the built-in forecast**
  under **Your house**. A home with solar keeps the answer it gave.
- If you have solar or a battery, separate grid sensors and no **Power you
  sell** sensor, HECS stops running your battery, cars and loads about five
  minutes after the update. Choose **Power you sell** to start it again.
- Until you do, **House usage now** reads unknown and **Health** says that
  there is no reading from "grid export". If nothing ever goes out to the
  grid, turn on **No power ever goes out to the grid** under the grid meter
  instead.
- With several direct inverter links, HECS may now need the size of all your
  batteries together. If **Health** asks for it, type it in the battery
  settings. Until then the battery level is unknown and HECS stops control.
- A car or load meter that reports something other than power, such as amps,
  now reads unknown and **Health** names it. Before, it could look idle.
  Choose a meter in watts or kilowatts.
- This month's cost can go up after the update, because days without readings
  now carry the supply charge too.
- In a home with a watched car or load, or a load that runs while its switch
  is off, the always-on figure starts again once. It reads unknown until HECS
  has seen three new nights.
- Known limit: if a load ran in the night before you update, the learned
  house use may need about a week to settle.
- Two devices saved with the same switch are not controlled until each has its
  own switch. **Health** names them. HECS stops its own charge there, or asks
  you to check.
- A Synergy plan that you already saved keeps its old feed-in price until you
  edit it. The ready-made Synergy plans now pay 2c, not 2.25c, outside 3 pm to
  9 pm.
- People in Home Assistant's read-only group can no longer use the HECS
  actions that change things, such as starting a battery charge.
- Reload an open HECS page once after the update. If a phone still shows
  "Configuration error", refresh Home Assistant, and close and reopen the
  Companion app if it was open during the update.
- If you pasted a power flow card by hand, copy it again from the HECS
  dashboard to get the new car readings.

### Safety and control

- Giving the battery back to normal now carries on when one step fails. HECS
  tries again, and tells you after three to five failed tries.
- If the inverter cannot be reached, HECS now remembers over a restart that
  the battery still has to be released. It tries five times, a minute apart,
  and then every ten minutes.
- After a restart or a lost reading, HECS no longer assumes that a charge or
  sale has stopped. It checks the meters and sends the stop again if needed.
- Once HECS has seen the battery back to normal, a charge or sale that you
  start yourself is now left alone, also by a reload or a restart. A restart
  before that can still end it.
- Disabling or deleting HECS now finishes when one device fails or hangs, so
  the others are not left switched on. Nothing new starts meanwhile.
- When HECS is disabled or deleted, it now tells you what it could not switch
  off or put back, such as a tank temperature or a car's charge limit.
- An export limit that you change by hand while HECS holds it is now left
  alone. Two exceptions: 5% or less of your own value, which HECS takes for
  its own 0, and your own old value, which it sets back to 0 up to 3 times.
- If your export limit sensor gives no reading and you typed no fixed limit,
  HECS now stops selling and **Repairs** says why. A limit that it cannot put
  back is named.
- Your inverter's own limits are now restored after a crash or power cut, also
  one during a battery hold.
- Inverter and battery messages now clear only when things are right again.
  One problem is told one way, and the message about stepping aside says that
  it lasts a day.
- A battery test that ends because the meters drop out now ends at once and
  puts the battery back to normal. Before, it could go on selling.
- Your own inverter actions that stop before the end now count as failed and
  are tried again.
- HECS no longer sells from the battery on a level that is more than six hours
  old. The battery test now waits for a battery that answers late.
- HECS now makes no planned sale from the battery while the live price to sell
  is below zero. A battery test can still sell for a moment.
- A silent battery now reads as unknown, not as empty, and is asked again. A
  level that is not a number is refused.
- With several batteries, the total level reads unknown when it cannot be
  worked out fairly, and **Health** says why. A total size that you type is
  now used, and a battery added later is counted.
- An inverter saved under two addresses is now counted once. An address that
  can only read no longer takes control away.
- Direct inverter links now check that they reached the same inverter after a
  lost connection. A solar string that does not answer is no longer counted as
  zero.
- Direct SolaX and Huawei links now read the battery's limit before every
  charge or sale.
- When a step fails with the SolaX integration, HECS no longer presses its
  send button, which could send the old order again.
- If HECS had to allow a Fronius to charge from the grid, it now takes that
  permission back afterwards.
- A Victron system that refuses to end a hold is now reported and tried again.
- When an inverter refuses a hold that must end a charge or sale, HECS now
  asks again within minutes. Before, the charge or sale could run on for up to
  ten minutes.
- Sungrow battery power above 50 W with no known direction now reads unknown.
- With more than one inverter, all now get their orders at the same time.
- A battery level that already holds is no longer written again and again,
  which spares the inverter's memory.
- A battery on hold now helps when the house would draw more than your grid
  limit, also while a car charges.
- Spare sun can now charge the battery during a hold or while a car charges on
  bought power. Before, it was often sold.
- A storm warning now stays until its own end has come. Cancelled trains,
  ferries or concerts, an older warning, or an end "for all areas except the
  hills" no longer drop it. Nor does a warning source that goes silent.
- The plan's reason now always says when the storm reserve cannot be reached.
- An error from a price service or a wind forecast no longer makes HECS
  unavailable.
- A computer clock that was wrong for a while can no longer keep a storm
  watch, a pool run or a trial of control going for months.
- You now get a notification when a restart ended **Charge battery now**.

### Cars and loads

- What HECS starts is now saved at once, so after a power cut it still knows
  to stop it. **Run now** requests and timed runs are kept over a restart too.
- A load that you switch on by hand is no longer stopped because HECS had
  started it earlier.
- Stopping something by hand now ends **Run now**, whoever started it. A car
  that stops by itself twice is left alone until it is plugged in again.
- When you delete a car or load, or give it another switch, HECS now stops
  what it had started or tells you, also when a stop was still waiting.
- A switch that HECS left on is now switched off later. One that you switched
  on yourself is left on, also when you delete HECS after a stop that failed.
  Before, HECS could switch off a pump or car charger that you had started.
- An air conditioner that takes only half a start, for example without its
  temperature, is now stopped later.
- A charger or plug that fails or does not answer no longer stops the whole
  update. The error shows on that device only.
- A load that will not switch off is now asked again, later less often, and
  you are told.
- A car's own charge limit that HECS raised is now put back, also when the car
  answers late or was deleted.
- When the car is unplugged at home, HECS now turns off the charger switch
  that it turned on itself. A switch that you turned on is left alone.
- Your own charger current is now given back when HECS is done with a charger,
  also after a pulled cable, a restart or a failed try.
- A charger set below the lowest current that HECS charges at now gets its own
  value back. Before, it was left high.
- A slow charger now gets time to show a new current, so the car is not
  stopped and started again and again. HECS also accepts a lower limit that
  the charger keeps.
- A charger that refuses a higher current is now asked five times, a minute
  apart, and then every ten minutes.
- A charger that still draws a little standby power, under 0.3 kW, now gets
  its own current back after a stop. Before, HECS waited for exactly 0.
- A short gap in a car's readings no longer makes HECS forget that the charge
  is its own.
- **Charge now** no longer ends because a car reading is missing for a moment.
  It now applies only to a car that HECS can start.
- More charger status words are understood, and an unknown word no longer
  reads as idle.
- Car battery size is now worked out only from a well measured charge, and not
  from an old level left over from before a drive.
- **Ready by** is now right on days you do not usually leave and for early
  leavers. Reminders give the same time as the plan.
- **Health** now names a car that waits because its power is unknown. The
  status says when the grid limit is the reason for waiting.
- A load that waits because nobody is home now says so. Advice for watched
  loads now keeps to allowed hours and **Away**.

### Money and plans

- With live Amber prices, HECS now plans no charge, sale or hold while there
  is no price. A hold for a storm, your reserve, a goal or a car stays.
- While Amber gives no price to sell, HECS no longer fills the battery from
  the grid for a sale at your typed price that it then refuses.
- A silent Amber demand window sensor no longer reads as off, also when it
  never answered after a restart. Meanwhile HECS makes no planned charge from
  the grid and no hold of the battery, and **Health** names the sensor.
- **Health** now says when only the price to sell is missing or out of date.
- Amber gaps of a second are closed, and a silent Amber price now reads
  unknown. With Nord Pool, today's prices are kept when tomorrow's fail.
- Past hours now keep their cost when you edit your plan. Savings and **Missed
  this month** keep the old price for those hours.
- A plan's cost for 30 days now has 30 daily supply charges. In the plan
  comparison, days without any readings carry none.
- The month's cost now includes the supply charge for days without readings.
  The **Costs** tab shows how many hours are missing.
- A battery is no longer credited or blamed for hours when it did nothing. A
  price change within an hour no longer shows as a gain or a loss.
- Sun that HECS holds back is now shown as lost, not sold, and messages say
  that selling is limited or stopped.
- While HECS stops selling below zero, past days and the AI comparison no
  longer count a loss for that sun.
- Sun that cannot be sold now counts as free when HECS picks the cheapest
  hours.
- Solar earns nothing in hours with no published selling price, with a note. A
  selling price above the buying price is now kept.
- Prices are now right on the nights the clocks change. In time zones with
  half or quarter hours, the day's money starts at local midnight and peak
  protection works.
- **Cost today** now restarts at midnight, and a kept price is the average of
  the whole hour. Costs read unknown until an hour has been measured.
- The yearly cost of **Always-on use** now uses your prices over 12 months,
  not one day's. On live prices it uses the last 28 days.
- Demand charges now take in public holidays, the month's last half hour and
  half hours cut by a restart. A peak reads unknown, not 0, until it has been
  measured.
- Planning for a demand charge now works with an aim of 0 kW and counts a
  small new peak once. Next month is planned on its own terms.
- The plan comparison now counts your own plan's demand charge and the special
  prices you really paid. A live price plan is priced only from hours that had
  live prices.
- HECS, and its **Compare power plans** action, no longer name a cheaper plan
  before a whole day of use or when your own plan's cost is unknown.
- Two plans with the same name now keep their own costs. The second one gets a
  number.
- The **Costs** tab now says what plan costs rest on and to ask your power
  company before you switch. It also says why a slightly cheaper plan is not
  named.
- **Find my plan** covers Western Australia with three Synergy home plans. In
  parts of regional Western Australia another company sells the power: type
  the prices from your bill.
- Homes on Perth time now see the Synergy plans, also under old time zone
  names. Darwin homes are asked to type their prices.
- Reading a bill now understands more ways of writing cents. A looked-up plan
  keeps its price names, and the demand charge note says where to type it.
- Workday holidays are now asked for before the first plan and for the past
  two months. A Workday error no longer stops HECS from starting.
- No charge is planned for a car that HECS cannot start or time. An appliance
  run on spare sun is now costed at the feed-in price.
- Battery goals now buy only what the sun will not bring, and allow for a
  battery that slows near full. A goal that cannot be met is not promised.
- The extra battery safety margin now grows only when the battery ran short at
  dear times. The bigger battery tip appears only when the sun filled it.
- The plan comparison, replay and what-if answers now stop when Home Assistant
  stops. A finished test run day is no longer lost.
- Shown savings now match the two costs beside them. Amounts that round to
  zero have no minus sign, and tiny or huge prices are plain numbers.

### Forecasts and learning

- Without an outdoor temperature, the forecast counted heating and cooling
  twice. In a simulation, a 36 kWh day was forecast as 45.4 kWh.
- Room warmth is now learned only while the same thermometers answer. An air
  conditioner on automatic teaches nothing unless it says whether it heats or
  cools.
- The outdoor temperature is now averaged only over time when it was known. A
  room forecast that did badly is still treated so after a restart.
- The sun forecast is now scored only on well measured days and hours, so a
  missing reading or a silent roof is not a dull day.
- If your sun forecast was saved twice, it now counts once. **Solar tomorrow**
  can then read about half at first. HECS corrects this itself in about a week.
- Sun that was held back is no longer learned as weak sun. The sensor for held
  back solar now turns on when HECS holds it back.
- Shade is no longer taken off twice. One failing sun forecast service no
  longer drops the others.
- **Health** and the plan's reason now say when the sun forecast is missing or
  ends too soon. **Solar left today** reads unknown, not 0, without a
  forecast.
- Car power that HECS cannot see is no longer taken for house use. House use
  reads unknown meanwhile.
- When a load's meter or switch stops answering, those hours are now left out
  of learned house use, for one day at most.
- A car or load that HECS only watches now stays part of house use, also when
  its switch is lost or in what the AI is told.
- Plugs, solar strings and house power sensors that are silent for 15 minutes
  are no longer believed. HECS works house use out from other meters and says
  so.
- Appliance runs are now learned only when seen from start to end. A partly
  seen run is marked.
- Past readings now teach HECS even when the solar inverter sleeps at night.
- Today's forecast correction now counts **Away** and **Guests** once and
  keeps the AI's adjustment.
- The always-on figure now leaves out watched cars and loads, loads that run
  while switched off, and hours it cannot trust. The weekly tip about night
  use leaves out what HECS runs.
- You can now choose the hours for the always-on figure, 1 am to 5 am by
  default. It reads unknown when its newest night is over 14 days old.
- The AI comparison no longer scores days with panels held back. It asks again
  when the model changes and counts only its own requests.
- HECS now says when the chosen AI task cannot be used, and what to do when
  the AI request count is damaged.

### Set-up and pages

- The inverter search now looks only at home networks, and a faulty device no
  longer crashes it.
- Set-up no longer takes one battery's, solar array's or grid meter's value as
  the value for all of them. It asks you instead.
- A wireless dongle is no longer filled in as the Huawei battery. A filled-in
  battery power now says that it is the power of this moment.
- Changing settings no longer skips the question for a lost grid sensor or for
  who controls a new battery. A chosen sensor for sold power is used beside a
  direct inverter link.
- A sensor or forecast that was saved twice is now counted once.
- Set-up keeps a forecast that has not loaded yet and removes only the panel
  group you clear.
- A price that HECS filled in is now accepted unchanged. Prices in the wrong
  unit are caught, and a doubtful bill price is asked about once.
- Set-up now refuses a switch that is already used and overlapping air
  conditioner limits. An appliance whose plug is offline can be saved.
- A bill reader or plan service that fails no longer leaves you stuck. You can
  go on by hand.
- Car settings now say what they need. The grid limit appears only for a car
  that HECS can steer.
- A damaged saved file no longer stops HECS from starting.
- The HECS tab and cards now load by themselves, also after a slow restart. An
  open page follows changed settings and asks you to refresh when a file is
  missing.
- **Home charging blocked** now shows only for a car that HECS could start. A
  car without a deadline no longer shows **Ready by**.
- The **Energy** page no longer calls HECS silent because you turned off one
  of its sensors. It names a turned-off power flow that is missing from a
  total.
- Notes about savings now mention only the solar or battery that your home
  has. A battery home without solar now gets an **Energy sold** total.
- The plan cost is now named with battery wear, and the **Energy** heading
  gives the real length of the plan.
- The HECS tab and cards now also open on an iPad or iPhone with iOS 15.4 to
  16.3. They look plainer there. Before, they stayed empty.
- The power flow card now shows when **House usage now** is turned off. It
  reads more power units and writes numbers in your style.
- The card now handles a wrong device clock, an unknown car location, a public
  charger and "not connected". A meter below zero reads 0 or "Check meter".
- Every air conditioner mode and activity is now named on the power flow card.
- A car plug sensor made as a helper now shows on the card. The card that HECS
  makes includes home charging power.
- Tapping Solar or Grid on the card now opens the right history. Arrows are
  explained only where shown, and large text fits.
- Cards now use your profile's clock and number style. The plan picture shows
  the right day in every time zone and says when it was drawn.
- The **Now** tab says when the battery level is a guess. No level or plan
  money is shown while the level is unknown.
- **Battery will run low** now shows unknown, not off, when HECS has no data.
  An appliance's **Running** sensor reads unknown while its plug is silent.
- Held phone messages now survive a restart and finished ones are cleared.
  Voice answers about money now give the price unit and the currency.
- A lost live price no longer lets your backup price add or remove the message
  about a price below zero.
- Alerts now stay in Home Assistant when the chosen phone is gone. A test
  alert names the phones it did not reach.
- Warnings about high use or a low battery are now taken away once they are
  over. A battery with no level is named.
- A message about a car that will be short, a charger fault or spare sun only
  charging is now taken away about 30 minutes after its cause is over. This
  needs message topics to be chosen.
- Repair messages now use the names on screen, and an odd Huawei login or a
  waiting order is explained. The **Cars** page still knows a charger whose
  mode control is off.
- HECS now writes much less to the SD card. In a simulation with made-up data,
  about 265 MB a day fell to about 10 MB a day.

### Privacy

- Diagnostics, which people often post in public, now show only numbers and
  plain states. Names and the place in a warning are left out.
- Forecast error messages no longer include your home's location. HECS refuses
  redirects and very large answers from Open-Meteo.
- More bill lines with account numbers, streets or health details are kept
  from the AI. A name can still get through, and the description now says so.
- The AI's daily review now names the energy of switched loads. The consent
  text and the help for the sun forecast switch say what is sent.

### Guides

- The homepage and a new guide on the maths and the physics now explain the
  sums behind HECS, with worked examples.
- The guides and SECURITY.md now say what the AI and voice assistants receive,
  including bill lines, review notes and whether a car is home.
- The safety guide now matches what HECS does with waits, tries, restarts and
  old readings. It says when a restart can end a charge you started by hand.
- The guides now say what HECS does without a live price, including the new
  Amber rules and the messages under **Health**.
- Troubleshooting now quotes the real field names, messages and load status
  words.
- The learning guide now explains the first days, what counts as learned use
  and what the always-on figure counts, air conditioning included.
- The guides now say what the plan and AI comparisons count, how a car's
  battery size is measured and what is held back from a bill or diagnostics.
- The guides no longer promise five phone messages that HECS never sent, such
  as a warning near a demand peak.
- The guides now use the on-screen names for sensors and set-up fields.
- Set-up advice is corrected, for example on price errors, OpenEVSE, cars with
  only a power meter and how old a reading may be.
- The guides now explain **Missed this month**, the power flow card, watched
  devices and the Synergy plans more correctly.

### For developers

- The demo and the simulated house are safer and closer to a real home.
- A new check looks for private data, the release zip holds only tracked
  files, and a release is refused when template prices are overdue.
- The developer guide and code style were tidied.

## 2.1.10

### Compare AI forecasts before relying on them

- Setup explains how to connect a provider, what it can add and how to
  stay local. Provider links use Home Assistant translation placeholders.
- Setup and the dashboard compare the percentage change in solar and demand
  forecast errors on the same completed days. These are accuracy figures.
  The cost estimate has its own coverage and accounts for known fees.
- Choose **Skip and use local forecasts** to keep forecasts local. To compare a second
  forecast, choose a Home Assistant AI Task and explicitly allow recurring
  requests. You can try a fictional example first. Existing installations
  without a task get one invitation inside Home Assistant.
- **Energy → Control → Learning and accuracy** shows separate solar and house
  errors, comparable cost days and the modelled difference after estimated
  fees when known. Actual savings are unproven until measured.
- Limit scheduled attempts by count and estimated cost. Failed requests count.
  Tests and bill reading are separate. Set a provider limit for actual charges.
  An existing AI task can still send forecasts. To receive a nightly review,
  enable it separately. Check any previously selected calendar on upgrade.
- Optional forecast adjustments keep the ten-day accuracy check and the 20%
  ceiling. HECS now checks each forecast separately and pauses adjustments
  after ten or more priced days with no cost advantage. Upgrades require ten
  fresh paired days because earlier scores could include incomplete days.

### More reliable meter checks

- Charging reports can lag the meter. HECS now checks the baseline before
  the rise, waits for steady power and skips ambiguous household changes.
  A short dropout no longer counts as a new charge.
- The old car meter score is archived. This diagnostic needs six new
  qualifying starts. The change does not reset other learning or change
  charging permissions.
- Load forecasts account for days with clock changes. Incomplete days no
  longer count towards the AI comparison.

[Setup and limits](https://github.com/araspa/ewma-hecs/blob/v2.1.10/docs/ai-comparison.md)

## 2.1.9

The release check rejected links in the setup translations. No installable
release was published. Version 2.1.10 includes the changes and the fix.

## 2.1.8

### Before peak prices

- Optional peak protection checks for a repeat of a high-use evening. The plan
  separates that allowance from energy already reserved for overnight use.
- In the last cheap interval HECS prices a smaller top-up if a cloudy spell
  could leave the battery short. Predicted solar above the request stays
  separate from the inverter command.
- Control stays off in Watch only. Check the location and plug signal for
  each vehicle after upgrading. Conflicting charger device targets now
  block automatic charging, including direct actions with a shared device ID.

### Charging safeguards and household power

- Cars now shows home and plug status and who started each charge. Automatic
  modes respect manually started sessions. Check each car for shared controls,
  stale readings and unsupported actions before enabling Control.
- **Evening battery top-up** is a separate opt-in from the overnight rule.
  Both previews stay separate from active permissions.
- Charger current settings are verified before a start. HECS waits for a
  confirmed stop before restoring the previous setting. Timers respect
  manual edits and skip gaps between bookings.
- Fixed loads need room for their full power. A metered pool counts powered
  minutes. The household forecast checks its accuracy against the last
  temperature reading before recommending early heating or cooling.
- Check charger power after a metering fault. An interrupted HECS charge
  needs a confirmed disconnection at home before another start. Fixed
  charging actions require room for the full configured current.
- Best time waits for a replacement schedule when an update interrupts
  planning. Watch-only completion alerts recognise measured home charging.
- Peak allowances follow available discharge capacity. A future battery
  goal keeps its actual deadline. Export price changes refresh the plan.

### Cars and home detection

- **Existing users** should check each car's **Where the car is** and
  **Plugged in** settings. Charging now requires a fresh vehicle location
  and a separate plug indication. Unconfirmed vehicles are excluded from
  home charging power. Remote commands stay blocked, including stops.
- **Cars** has an optional **Top up before morning solar** switch for each
  eligible vehicle. Its Watch-only preview stays separate from control.

### Battery planning and forecast learning

- Optional peak protection checks the cost of running short after peak as well
  as during it. The Energy card shows when the planned charge may fall short.
- A new evening AI forecast no longer replaces today's prediction before it
  can be scored. Forecasts are matched by day and source. Existing scores
  without source information start fresh.
- Watch-only installations remain in Watch only. Peak protection and AI
  voting remain optional.

## 2.1.7

### MAJOR GRAPHICS and Layout uplift

- Open **Overview → HECS** for the power diagram, compact controls, the
  36-hour plan and configured cars. The same layout serves new and existing
  installations. Refresh once as an administrator to finish setup.
- A notification links to the new location. Where Overview is generated,
  managed in YAML or already has a conflicting tab, look for **HECS** in
  the sidebar. Recognised HECS dashboards keep their direct links. Mixed
  and customised dashboards stay in place.
- The dashboard now loads versioned card resources for mobile clients.
  If a phone still shows a configuration error, close and reopen Home
  Assistant to refresh its frontend.
- Mobile checks run in WebKit and Chromium on every release.
  [Explore the simulated gallery](https://github.com/araspa/ewma-hecs#read-the-dashboard).

## 2.1.6

### MAJOR GRAPHICS and Layout uplift

See where power is going now, then check what changes over the next 36 hours.
The new power flow card adapts to the cars, circuits and appliances you set up.
[See the dashboard gallery](https://github.com/araspa/ewma-hecs#read-the-dashboard).

- Add **Power consumption now** to a dashboard with `hecs.get_power_flow_card`.
  Follow the arrows between solar, home, grid and battery. The diagram includes
  configured cars, air conditioning, pool pumps, hot water and other loads.
- Check meter totals from the same HECS sample. The paths between meters are
  estimates. Missing power stays separate from zero, and a car away from home
  does not show a charging flow at home.
- Open **Flow readings and sources** to inspect individual sensors. The card
  ships with HECS and works in Watch only.

## 2.1.5

- Energy, Cars and the control card now open with live readings and a shorter
  route to the underlying Home Assistant entities. Inspect the forecast
  interval by interval. The original Home Assistant layout remains available.
- Review battery actions, price changes and forecast lows on a sharper plan
  chart. Missing readings and export credits keep their meaning.
- Setup keeps Watch only when you skip optional steps. Settings protect against
  overwriting a newer save.
- Solar charging now accounts for power already committed to running loads.
  A higher-priority car can keep its place while a pump finishes its minimum run.
- Existing dashboards are unchanged. After updating and restarting Home Assistant,
  refresh the browser and generate fresh copies with `hecs.get_dashboard`
  and `hecs.get_control_card`. See the [dashboard guide](https://github.com/araspa/ewma-hecs/blob/main/docs/dashboard.md).

## 2.1.4

- Simplified setup guides and clarified the scope of simulator tests.
- Updated the guidance for local reports and bug reports.
- No changes to settings, controller behaviour or energy calculations.

## 2.1.3

This release includes the battery, pricing, vehicle and dashboard fixes listed
under 2.1.1 and 2.1.2 below. Existing dashboards are preserved. Regenerate a
copy of the Energy page and control card to see the new sections.

- Compare metered energy cost with the battery decisions HECS recorded in
  Watch only. The five-minute comparison shows matched hours, gaps, stock
  credit, additional wear and meter discrepancies. It estimates an alternative
  cost. Your electricity bill remains the reference.
- Check battery capacity and round-trip efficiency against separate charge and
  discharge runs. Planning keeps the configured values while evidence is weak.
- Test the schedule against less solar and more household demand. The optional
  peak feature can use a longer fixed-price forecast. Check the backup reserve
  separately from energy above the reserve.
- See a forecast and a simple baseline for each configured room. Comfort
  observations do not start or stop heating or cooling.
- Compare tariffs on complete calendar days. Preserve verified live-price
  coverage across restarts. Display measured power separately from advice.
- Plan charts use larger labels on phones and preserve every plotted interval.
  The self-use explanation identifies projected flows. A charging car reports
  the solar shortfall during the delay before an automatic pause.
  Filtered smoke tests verify that the control switch stays off during the
  initial observation. Unknown scenario names can no longer pass an empty run.
- Watch only hides immediate controls. Existing manual choices, inverter limits,
  storm protection and charge permissions still apply. For mobile EVs configure
  a location sensor. Confirm actual export eligibility before entering a credit.

Read [the comparison guide](https://github.com/araspa/ewma-hecs/blob/v2.1.3/docs/field-comparison.md)
for the assumptions, limitations and first checks.

## 2.1.2

- Added optional battery protection before a peak price window on fixed plans with
  no export credit. It starts off. The plan reports the evidence and projected charge.
- Added a way to specify unpaid exports during setup. Confirm the actual credit on a bill.
- Climate advice now uses the rest of the current price interval, accounts for heat loss
  during preconditioning, rejects unreachable targets and compares usable AC energy.
  A room already outside comfort sets the heating or cooling direction.
- A car with a configured location must be confirmed home for charging commands.
  Checks cover delayed tasks, retries and restoration. Away charging no longer counts
  as local car demand.
- Added a guide to the energy model, comparison projects and reproducible field checks.

## 2.1.1

### Battery control and charging

- A sudden level change can stop a forced charge or sale at its limit while HECS
  waits for confirmation. It cannot start a new one.
- An interrupted test cannot start a pending trial. Trial expiry takes effect before new
  commands. A test stops if permission to sell is withdrawn or its power no longer fits.
- A change of direct device invalidates the old test. A fresh phase or battery pack can no
  longer stand in for a missing, invalid or stale reading from another.
- Cars, the house battery and multiple bookings share the site limit. Lower power limits
  take effect on the next decision. A monitored car without controls refuses Charge now.

### Meter readings and comparisons

- Automatic plan comparisons use the home's feed-in terms. A template cannot add
  export credits the home does not receive. Separately entered offers keep their rates.
- Energy crossing an hour boundary follows the measured ramp and the price on each side.
  Tariff windows are weighted by duration. Duplicate and older readings are ignored.
- Test runs preserve the order and power of decisions, reject incomplete coverage and
  missing live prices, and value the energy left in the battery after charging losses.
  Earlier totals are retained separately and no longer count towards this estimate.
  Allow a fresh complete day in Watch only before expecting the first new comparison.
- Replay accounts for taper and final battery level. If a new replay lacks sufficient
  evidence the old result clears. Both comparisons are estimates.
- The battery size estimate now shows the size used for planning separately. Efficiency
  uses hours with matching meter totals and battery levels at both ends.

### Dashboard and Assist

- Regenerate the dashboard and control card after upgrading. Saved dashboards are not
  replaced. Keep a copy of customised views and compare them before switching.
- The dashboard distinguishes advice, tests and active control. It dates comparisons,
  shows extra cost as well as savings, and handles missing values. The battery chart
  starts at the measured level.
- Assist separates measured battery power from advice, respects exact run lengths and
  dates the battery level at the end of the interval. A missing review for yesterday
  is reported as missing. See the updated answer fields in the automation guide.

## 2.1.0

A fair test run while HECS only watches, so you can see it beat your own set-up before you hand
it the battery.

- **Test run: HECS would have saved yesterday.** While something else runs the battery, HECS keeps
  the decisions it makes every few seconds. Each hour it plays them against what really happened:
  the real sun, use and prices, with a battery of its own that starts each midnight at your
  battery's real level. Each morning the sensor shows what you paid yesterday, what HECS would
  have paid, and the totals over the last 60 days. Unlike the replay it uses the forecast of the
  time, so a day the forecast got wrong counts against HECS.
- Both sides are priced from the same hours. At midnight the energy each side left in its battery
  is counted at the cheapest price of the day, so a fuller battery is not counted as money lost.
- A day with a restart, a gap in the meters, or **Control** on is left out of the test run.
- The test run is on the **Money** card of the dashboard, shown once a day has been compared.

## 2.0.0

HECS checks that it can steer your battery before it does, and plans with more of what a bill
really charges.

### Safety

- **A battery test.** **Test the battery control** asks the battery to hold, charge and sell for
  two minutes each, checks each step on the meters, and puts everything back. It is refused in
  **Watch only**. **Health** says so while **Control** is on and the test has never passed.
- **Try control for 24 hours.** One day of **Control**, then it turns off by itself. It runs the
  test first if needed. **End the trial now** stops it early.
- **A new set-up needs a new test.** Change the inverter, its connection or the battery meters
  after the test passed, and HECS asks for the test again.
- **HECS steps aside when something else steers the battery.** Ten minutes of charging or selling
  it did not ask for, or three ignored orders in a day, and it only watches for a day. **Take
  control back** puts it in charge again.
- **Storm watch.** HECS can read your weather warnings and wind forecast itself, and keep the
  storm reserve while a storm, lightning, hail or strong wind is near.
- **No selling below zero.** With an inverter setting that limits selling, HECS sets it to 0 while
  the selling price is below zero, checks on the meter within 2 minutes that it worked, and puts
  your own limit back afterwards.
- A battery level or temperature that stops changing for 6 hours, and a price that is out of
  date, are no longer acted on.
- A house that had **Control** on before the test existed is not stopped after the update. It
  gets one note asking for a test. This note has not been checked on a real house yet.
- A security review found no serious problem. Small fixes from it: a bug report no longer hides
  every copy of a short inverter code (which would have shown what the code is), Assist questions
  and **Set a price event** refuse impossible numbers, and a plan lookup stops reading an answer
  bigger than 32 MB. The privacy page now says that Modbus on your home network is not encrypted.

### Money

- **Find my plan (Australia).** Pick your retailer and postcode and HECS fills in the prices from
  the plans retailers must publish. The postcode never leaves your house. WA and the NT are not
  in the published plans.
- **Demand charges.** HECS tracks the highest half hour of the month in your window, plans the
  battery against a new high, and pauses cars and flexible loads near one. The planner can only
  choose inverter modes, so the battery covers whole half hours or none.
- **Value of a stored kWh**, **Sun lost to the selling limit today** and the **Demand charge
  this month** sensors.

### Battery

- **A battery goal.** "At least 80 % by 17:00" every day, or once with the new `by` field of
  `hecs.charge_battery`. **Battery goal status** says whether it is on track.
- **Charging slows near full.** HECS learns where your battery slows down and plans with it.
- **How careful to be with the sun** now tunes itself from how often the forecast was right.

### Cars

- **Fill from the grid up to**: cheap grid power fills only to this level, and spare sun does the
  rest.
- **Be ready for when it usually leaves**: HECS learns the usual leaving time.
- **The car's own charge limit** can be raised to your target while the car is plugged in at
  home, and is put back when it is unplugged or leaves, even if the car or the limit is later
  taken out of the settings.
- **Start on spare sun when it covers** a share you choose, from all sun to half.
- **The car's timer**: for a car HECS cannot start and stop, it writes the cheap time it booked
  into the car's own timer.
- **Last charge** shows each session: how much came from sun, battery and grid, and the cost.
- **A Cars page**: ask `hecs.get_dashboard` for the `cars` view. Pick each car's mode on its
  tile, or set every car at once with the **All cars** buttons (Charge now asks first). Each
  car has a 12 hour graph of its level and power, and the page names who gets the spare sun
  first.

### Loads

- Flexible loads pause near a new demand peak. Air conditioning, **Run now** and anything you
  switched by hand never pause.
- **Extra heat on spare sun**: a hot water system or thermostat is set a little hotter while
  the sun is spare, and put back after.
- **Pool water temperature**: warm water gets more filtering minutes than cold.

### Alerts

- **Topics and quiet hours.** Choose safety, money, battery, cars, loads, reports and advice.
  Messages in quiet hours wait and arrive as one. Urgent ones, such as HECS stepping aside or a
  storm watch, do not wait.
- **Send a test alert**, an **Evening report** at a time you choose, and at most one tip a week.
- A message is taken away again when the thing it was about is over.
- A house set up before topics existed keeps hearing what it heard before.

### Setup

- New wizard steps for storm watch, the selling limit, topics and quiet hours. Anything you skip
  can be set later under **Configure**.
- The built-in dashboard and control card have a **Safety** part and tiles for the new sensors.
  Each only shows while it has something to say.

### Insight

- **Always-on use**: what the house draws when nothing is running.
- **Top saving**: the one change worth most to you, once there are 28 days to judge.
- **What the plan would have saved**: a weekly replay of the last 28 days with hindsight.
- **Solar forecast hit rate.**

### Fixes

- A saved file with a part of the wrong shape (cars, loads, load care, appliances or the
  car-limit list) no longer stops HECS from starting: that part starts empty.
- The home battery no longer empties into a car charging on cheap power, in its booked time or
  on Charge now. It holds as soon as the car draws power, also after the car pauses, and runs
  the house again when the car stops. A car that was asked to start but does not charge keeps
  nothing from the house. While the battery holds, the house runs on the grid, so the car's
  charge rate, Charge now included, leaves room for the house under the main breaker. Inside a
  demand window the battery still runs the house, and a car charges no faster than the room
  left on the grid: what the battery gives the cars beyond the rest of the house is not room
  for any car. HECS does not hold the battery there, so it may still cover part of the car.
  It needs battery control: in Watch only, or with no inverter connection, nothing changes.
  This was in 1.5.0 too.

### Licence

- Release packages include the PolyForm Noncommercial License 1.0.0 and
  required attribution. See the current [NOTICE](NOTICE) and [AI policy](AI_POLICY.md)
  for all versions from v1.0.0 onward.

## 1.5.0

You choose who gets the spare sun.

- **A new settings page, "Who gets the spare sun".** Put the home battery, the cars and the
  loads in your own order. The first in line takes what it can use and the next one gets the
  rest. It is in **Configure** as soon as there are two things to put in order.
- **Default priority** gives the home battery first access to solar, followed by the cars
  and then other loads.
- **The home battery hands over gently.** It used to keep all the sun until 80 % and then give
  the car all of it in one jump. Now the car gets a growing part from 80 % to 95 %, so it starts
  at low amps and speeds up while the battery keeps filling. Both levels can be changed. The
  same number twice gives the old single step.
- A battery that cannot take all the sun no longer holds anything back: what it cannot use goes
  down the line within a minute, also below 80 %.
- "Hand over sooner on a sunny day" (the start at 30 % when the day's sun easily fills the
  battery) is now a setting. It is on, as before.
- The plan follows a saved order. A car or load ahead of the battery in Smart mode gets its
  time slots first and may be planned on sun the battery would otherwise store.
- The **Spare sun now** sensor has two new attributes: the order in use, and how much the
  battery is handing over.

One thing changes without you doing anything: with a car in Solar mode, the battery now shares
from 80 % and so reaches full a little later than before. Set both levels to 80 to get the old
behaviour.

## 1.4.3

One fix, found by the simulated-house test of 1.4.2.

- **A question asked while a plan is being made gets an answer.** "Best time to run" could
  answer "There is no plan yet. Try again in a minute" when it landed in the instant a new plan
  was being worked out, most often just after the meters came back. The new time slots and the
  new plan now change over together.

## 1.4.2

- **A plan made before the battery level could be read is made again as soon as it can.** After
  a restart the first plan can run before the battery sensor is ready. HECS then planned as if
  the battery sat at its reserve and kept that plan for up to five minutes. In that time it said
  "The battery is at its reserve, so the grid is running the house" while the battery ran the
  house, and "Battery runs low at" showed the present time. Close to sunset that could also send
  a false battery warning. Now the plan is made again on the first good reading, and a plan made
  on a guessed level never sets "Battery will run low".
- At night the sentence reads "The battery is running the house". It used to say "Solar and
  battery are running the house" with no sun at all.

## 1.4.1

Calculation and Home Assistant fixes. Existing settings are unchanged.

Safety and limits

- **Solar car charging drops to the breaker limit at once.** It used to step down 6 A every 45
  seconds, even when the house was over its import limit.
- **An export limit from a sensor is now used everywhere.** It counts for "solar limited", so
  held-back sun is not learned as a weak day, and it caps the battery when it sells.
- **The export limit sensor must read in W, kW or MW.** Any other unit is left out, the fixed
  limit is used, and a new repair says why.
- **A lowest battery level of 0 % is kept.** It used to turn into 10 %.
- A job with a deadline inside a half hour books only the time before the deadline.

Watch only

- **The control card says what Watch only means.** It used to say HECS was running the house.
  It also says so when HECS is not reporting.
- Car and load statuses start with "Watching only" and say what HECS would do, such as
  "Watching only: spare sun could charge it now". Battery advice ends "(advice only: watching
  only)".
- The docs now say that turning Watch only on hands back, once, what HECS itself had started,
  and then sends nothing.

Money

- **Half hours that cross a price change pay both prices**, by time, on the local clock. This
  also holds when live prices come in UTC.
- **"Cheapest power plan" stays on your own plan** unless another is cheaper by more than 2 %
  and more than 1.00. It used to flip on a difference of cents. New attribute
  `switch_would_save`.
- The best case in the plan comparison starts from the real battery level and carries nothing
  over a gap in the history. It can no longer come out worse than what really happened.
- An export price typed in cents, such as 1.5, is read as 1.5 cents.
- Price lists whose key names the unit (`price_ct_per_kwh`) are read in that unit.
- A small negative price in cents no longer trips the "price too small" check.
- A kept live price is averaged over the minutes it applied.

Learning

- **The load forecast score compares the same hours on both days.** A day with a gap used to
  make the forecast look better than it was.
- The today-so-far correction is used only from 13:00, with at least ten morning hours
  measured. That is how it was tested before being switched on.
- History read on the first start treats a power statistic with no unit as W.
- A person in another named zone, such as work, counts as away.

Smaller

- "Battery will run low" leaves out the battery reaching its reserve while power is at its
  cheapest.
- The battery charge target survives a restart.
- A damaged field in the saved state no longer stops the rest from loading.
- A plan period left at its defaults keeps its days and direction.
- The dashboard and control card leave out parts the house no longer has.
- One broken notify target no longer stops messages to the others.
- An inverter that does not answer says "it took too long".
- Trust shows whole per cent; "house holds" shows hours to one decimal place.
- Old public holiday answers are dropped after two months.
- Docs: install from the **Marketplace** on Home Assistant 2026.11 and newer, or HACS on
  2026.10; past days read from hourly history can cost a few per cent low on a single grid
  sensor; backup time leaves out cars and switchable loads.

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
  changes for a single half hour.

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
review, with before and after pictures, is in [dev/screen-review](dev/screen-review/progress.md).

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
  and the plain-words rules.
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
