# Changelog

Versions follow [semantic versioning](https://semver.org). The newest is first.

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
