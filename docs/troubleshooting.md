# Troubleshooting

Start with the **Health** sensor. It says *All good* or tells you what is wrong, and the list in
its `problems` attribute has one line for each problem.

## It does not do anything

| Look at | What it means |
| --- | --- |
| **Mode** says *Learning* or *Ready for control* | HECS is in learning mode. It watches, learns and advises. Turn on **Control** when you are ready. |
| **Plan and reason** ends with *(advice only: learning mode, control is off)* | Turn on **Control** |
| It ends with *(advice only: no inverter control)* | You chose **Just watch** for the battery. Pick a way to control it under **Configure**. Cars and loads still run. |
| A car or load says *Learning: control is off* | Turn on **Control** |
| A car says *Watching: no charger control* | The car has nothing HECS can switch. Add a switch, a number or actions to it. |
| A car or load status starts with *Watching only*, or the reason ends with *(advice only: watching only)* | **Watch only** is on, so HECS never controls anything. Turn it off under *Your house* if HECS should run the house. |
| A load says *There is enough spare solar power to run it now*, *Power is cheap now* or *Off. No spare sun or cheap power right now*, and nothing happens | That load only has an energy meter. HECS tells you. You switch it on. See [loads](loads.md#only-an-energy-meter). |
| A car or appliance says *Waiting: the grid is off* | Your [grid outage sensor](safety.md#grid-outage-sensor) says the grid is off. HECS carries on after it has said on for 5 minutes. |
| **Plan and reason** says *waiting a moment after the start* | HECS waits for your meters after a restart. Give it a few minutes. |
| **Battery command** is *self-use* all day | This is often right. With one price all day, or a lot of sun, there is nothing better to do. |
| It never charges from the grid | Is **Charge from the grid** on? Is the gap between your prices bigger than the battery's losses? [Power plans](power-plans.md) explains this. |
| It never sells | **Sell from the battery** is off until you turn it on. It is missing when HECS cannot make your inverter sell. |

## Messages under Health

### No reading from: ...

A meter gives no number, or has not reported for 15 minutes. A power sensor in the wrong unit,
such as amps, gives no usable number either.

1. Open **Developer tools > States** and look at the sensor.
2. If it is *unavailable*, the problem is in that integration. Reload it.
3. If it has a new name, change it in the HECS settings.

*Fresh readings* means that every meter stopped at once. Look at the inverter's connection.
Solar that is unavailable at night is fine. HECS counts it as zero.

*grid export* means that you chose separate grid sensors but none for the power you sell. With
solar or a battery HECS needs it. Open **Configure**, go to the grid meter and fill in **Power you
sell**. If your system is set so that nothing goes out to the grid, turn on **No power ever goes
out to the grid** on the same page instead. Do not use a sensor that you made yourself and that always
says 0: it never reports again, so HECS takes the meter for silent.

### The house power sensor has not reported for ... minutes

The sensor in **House power** has been quiet for more than 15 minutes, so HECS works out the
house's use from the other meters. Reload the integration behind it.

### A sensor shows the same number for hours

A sensor that stops reporting is one thing. This is a sensor that keeps reporting, with the same
number every time. A steady number is often true, so HECS says *looks stuck* or names the sensor
only when something else shows that the number had to change:

| Sensor | When HECS says so |
| --- | --- |
| A power meter (grid, house, solar or battery) | The same number for two hours, not zero, while what comes into the house stops adding up with what it uses |
| Battery level | The same for two hours or more, while the battery's own power says that at least a tenth of its size went in or out |
| Outside temperature | The same for twelve hours, while the weather forecast changed by 3 degrees or more |

1. Restart the device, or reload its integration.
2. If it comes back the same, choose another sensor in the HECS settings.

If more than one power meter stands still, HECS names them all, because it cannot tell which one
is wrong. This is a warning only. Planning and control do not change.

It stays quiet when it cannot know:

- A power meter is judged only in a home with a **House power** sensor and a sensor for every
  other flow, and only after those meters have been seen to add up for at least an hour.
- With meters in whole kilowatts there may never be enough to go on.
- After a restart it needs two hours again, or twelve for the temperature.
- The indoor temperature is not judged. A steady room is common.

### One battery does not say how big it is

HECS cannot work out how full several batteries are together without their sizes. In the battery
settings, type the total size of all of them.

### ... did not answer

HECS is connected to your inverter itself, and the inverter is silent. Often it comes back within
a few minutes. If not:

- Close the maker's app and anything else that uses the inverter. Many accept one program only.
- Its address may have changed. Give it a fixed address in your router. Then forget the
  connection under **Configure > Inverter connection**, and look for it again.
- If the password was changed, do the same and type the new one.

[Connect your inverter directly](connect.md#if-it-is-not-found) has more.

### No new forecast for over 6 hours

Open-Meteo or your forecast integration did not answer. If you have panels, this is about the
forecast of the sun: a weather service that still answers does not replace it. The text in
brackets says why. HECS keeps using the last forecast and tries again by itself. *429* means that
too many questions came from your internet address, and HECS waits three hours.

### ... there is no built-in forecast

The line reads *Nothing is sent until you say so, so there is no built-in forecast of the sun or
the temperature*. In a house without solar the built-in forecast stays off until you agree to it.
Turn on **Use the built-in forecast** under **Configure > Your house and Watch only**, or fill in
**Weather** there for the temperature.

### The export limit sensor gives no usable reading, or reads in the wrong unit

The sensor in **Export limit sensor** cannot be used. If you also typed a fixed limit, HECS uses
that. If you did not, HECS does not sell from the battery until the sensor reads again. The
sensor must give power in W, kW or MW. **Repairs** says the same.

### The battery level rises when the meter says it is emptying

The battery sensor counts the other way round. Open the HECS settings and flip the battery
direction. Until then every plan is wrong, so do this first.

After the flip, give the battery about four hours of real use. HECS then finds the hours it saved
the wrong way round, corrects them, and learns the house again from them. The message goes by
itself. If it stays for more than two days, the sensor may have changed its own direction: look at
the level and the power in Home Assistant while the battery charges.

### Energy in and out differ by ...%

What goes into the house should equal what comes out. When it does not, one meter is wrong. The
usual causes:

- A power sensor with the wrong direction, often the grid
- Solar counted twice, or one inverter missing
- A battery or car charger that sits on the other side of the grid meter
- A sensor that updates far less often than the others

Turn on one big thing, such as a kettle, and watch **House usage now**. It should rise by about two
kilowatts and nothing else should.

### The battery did not charge when asked

HECS gave the order and the battery did something else, five times.

1. Try it by hand with the inverter's own entities. If that does not work either, the problem is in
   that integration.
2. Check that the inverter's own timers and AI modes are off, and that no other optimiser runs.
3. Check that the battery is not full, cold or protecting itself.
4. Look at your brand's notes in [Inverters](inverters.md).

### The inverter did not take the order

Home Assistant reported an error when HECS tried. The rest of the line says what it was.

| Text | What to do |
| --- | --- |
| *... is not available* | The inverter's integration is off line. Reload it. |
| *... has no option called ...* | A setting has other names on your model. Please [report it](#report-a-problem). |
| *No actions are set for ...* | Fill in that action in the settings. See [Custom actions](inverters.md#custom-actions). |
| *Your own actions for ... stopped before the end* | A condition, a wait or a stop in those actions ended them early. See [Custom actions](inverters.md#custom-actions). |
| *The action ... is not available* | That integration is not loaded, or the action has another name |

### Check these panels

One group of panels makes less than it should compared with the others: shade, dirt, a tripped
breaker or a broken part. Look at the inverter's own app before you climb on the roof.

### The car did not start charging when asked

- Is the car plugged in properly, and is its own charge limit above the target?
- Does the car or the charger have its own timer? Turn it off.
- Some cars fall asleep and need to be woken by their own app.
- See [Cars and chargers](chargers.md).

### Charging or control is blocked

| Text after the name | What to do |
| --- | --- |
| *charging blocked. Check for shared vehicle sensors or controls in settings.* | Two cars or devices use the same sensor or control. Give each its own. |
| *not controlled. Another car or load in HECS uses the same switch.* | Give each car and load its own switch in settings. |
| *charging is blocked because its power could not be checked.* | Check the charger, then unplug the car and plug it in again. |
| *switch is on but pump power is unconfirmed. Runtime paused.* | Check the pool pump and its power sensor. |

A car with a cable sensor and no power meter needs a reliable charging status or switch reading
before HECS starts it.

### The house meters see ...% of the power this car reports

HECS saw a repeated difference between the charger reading and the rise in
whole-house demand. Check the source, its W or kW unit and whether the house meter
includes the charger. Compare steady readings with an independent charger meter
if one is available. A large appliance stopping or a delayed car update can
distort this estimate. Do not infer phase count or change wiring from this score.

HECS waits for stable power, skips uncertain starts and requires a sustained
idle period before counting again. The diagnostic starts fresh on upgrading
to 2.1.10 and needs six qualifying observations. It sends no control commands.

For example, a one-third match does not prove the car is using three phases.
Check **Phases** against the car's actual draw and compare independent,
time-aligned readings. On a multi-phase supply, use
[Phase monitoring](chargers.md#phase-monitoring) to look for another load,
generation or battery response on a different line.

### The car is connected but its plug status is unknown

Check the vehicle tracker and cable readings together. Some trackers repeat
the same home state on every update. HECS now follows an uninterrupted chain
of home reports. An actual trip, a missing tracker or a gap longer than
15 minutes breaks that chain. Wait for fresh cable and configured power
and level readings at home before expecting a start. A tracker by itself
cannot establish a connection.

### The phase monitor is missing or shows gaps

Save at least one grid current under **Configure > Phase monitoring**. Check
that the entity is enabled and reporting every two minutes or faster. A
missing voltage or power can leave current visible. For a line suggestion,
use independent charger power, current and signed grid power on all three
lines. Check **View readings** for the sample age. If the car charges away
or its location is unknown, its power is excluded from home learning.

### The outside temperature has not been reported for ... hours

The outdoor sensor or weather feed stopped sending. HECS uses the forecast until it is back.
Reload the integration behind the sensor.

### A smoke or gas alarm is on

One of the alarm sensors you chose says *on*, so the air conditioning is kept off. If there is no
alarm, the sensor is stuck: fix it, or take it out of **Your house** in the settings.

### The grid sensor gives no answer

The sensor you chose in **Is the grid on** has not answered for 15 minutes. HECS keeps what it
last knew, so it still waits if the sensor last said the grid is off. Reload the integration behind
the sensor, or remove it under **Your house**.

### The charge you asked for ended while Home Assistant was off

This notification follows **Charge now for** after a long stop. HECS could not be sure the charge
was still its own, so it did not stop the charger. Check the car.

### The battery charge has ended

You asked HECS to charge the battery to a level, and Home Assistant restarted before it got
there. HECS does not start buying again by itself. Ask again if you still want the charge.

### Could not switch it, or could not reach the charger

The switch or charger did not answer. Reload its integration. Batteries in a remote switch run
flat, and Wi-Fi plugs fall off at the far end of a garden.

### Could not set its temperature, or could not reset the charger current

The air conditioner started but did not take its temperature, or the charger did not take its own
current back after a charge. HECS still switches the air conditioner off, and it tries the current
again while the car is plugged in. Reload the integration of that device. If the value stays
wrong, set it yourself.

### The battery control has not been tested

**Control** is on and the battery control has not passed a test. Press **Test the battery
control** on the HECS device when it suits you. After dark is best. See
[the battery test](safety.md#the-battery-test).

### Something else charged the battery, or the battery did not follow HECS

HECS has stepped aside. Something else steered the battery for ten minutes, or the battery
ignored HECS three times in a day. HECS only watches for a day, then tries again.

1. Find what else steers the battery: the inverter's own timers, its app, Amber SmartShift, or an
   automation of your own. Turn it off, or set HECS to **Watch only**.
2. Press **Take control back** when it is gone. HECS then believes you for a week.

See [when something else steers the battery](safety.md#when-something-else-steers-the-battery).

### The export limit did not stop the selling

HECS set the export limit to zero while the selling price was below zero, and the meter still saw
power going out. It put your limit back and does not try again until the next day. The same goes
for *The export limit kept going back to its old value*. Check the setting you picked under
**Setting that limits selling**. See [export limits](inverters.md#export-limits).

*HECS was stopping the selling when it restarted and lost your export limit* means just that.
Open the inverter's setting and check that it is not still at zero.

### The battery level has not reported for ... hours

The battery level has not reported for six hours. HECS warns you and does not sell from the battery
until it reports again. For everything else it still uses the last value.
An indoor temperature gives the same kind of line after six hours, but HECS stops using
an indoor temperature that has not been reported for one hour. Learning about the house and advice
for heating and cooling wait until it reports again. A power meter that stops for some minutes
shows the same kind of line. Reload the integration behind the sensor.

### The price is out of date

The live price stopped coming, so HECS does not act on an old one. Look at the price integration.
*There is no live price, so the fallback is used* means there is no price for now, and HECS uses
the prices you typed. With Amber you also see this when its sensors gave no price for 15 minutes.

### There is no live price to sell

This line also reads *The price to sell is out of date*. The price to buy is there, but the price
to sell is missing or too old. HECS uses the price to sell that you typed for its sums. With Amber
it also does not sell from the battery by itself until the price is back. Look at the price
integration.

### ... does not say whether the demand window is on

The demand window sensor of Amber has not answered for 15 minutes. HECS starts no planned charge
from the grid until it does. A charge you ask for yourself, storm watch and a special price still
charge. If you asked for a battery level by a set time, HECS does not buy for it until the sensor
answers. Look at the Amber integration. If your plan has no demand window, disable that sensor in
Home Assistant.

### The demand charge settings do not make sense

Something in the demand charge part of your plan cannot be used. HECS does not track the charge
until you fix it under **Configure > Power plan and prices**. See [demand charges](power-plans.md#demand-charges).

### The battery test failed

**Battery control test** says *Failed: the battery did not charge when asked*, or hold or sell.
The order went out and the battery did not do it.

- Check the inverter's own timers and modes, as under
  [The battery did not charge when asked](#the-battery-did-not-charge-when-asked).
- *Could not be judged. Try again after dark* means the sun was charging the battery or running
  the house. Run it again at night.
- *The battery is full, so charging could not be tested* and *The battery is too low to test
  selling* skip one step. The rest still counts.

### AI second opinion

| Message | What to do |
| --- | --- |
| *The chosen AI task cannot be used now. Check it in Home Assistant or choose another one.* | Check the AI task in Home Assistant, or choose another one. |
| *The saved AI request count could not be read, so no AI requests are sent. Restore a Home Assistant backup from before this happened. Removing HECS and adding it again also works, but that deletes its settings and all it learned.* | Restore the backup. Removing HECS is the last resort. |

## Messages while you set it up

| Problem | Why |
| --- | --- |
| No inverter answered, or the login is wrong | See [If it is not found](connect.md#if-it-is-not-found) |
| *Check that the sensor shows a number in W or kW* | The sensor gave HECS no usable number. Is its integration loaded? |
| The price is too big or too small | Check the unit you chose: 32 in cents or pence, or 0.32 in dollars, pounds or euros |
| A period starts and ends at the same time | Choose another end, or 00:00 for both if the price applies all day |
| The actions are wrong | Each action needs an `action:` line. Copy one from **Developer tools > Actions**, in YAML mode. |
| *Enter a four-digit postcode, including any leading zero* | **Find my plan** needs the postcode where the power is used |
| *No plans found for this retailer and postcode* | Try another retailer, or type your prices yourself |
| *The published plans could not be read just now* | The plan register did not answer. Try again later, or type your prices |
| *HECS could not read this plan* | Pick another plan, or type your prices yourself |
| *HECS is set to watch only, so it does not test the battery* | Choose **Configure**, then **Your house and Watch only**, and turn **Watch only** off first |
| HECS needs a way back | Every inverter that can be told to charge must also be told how to go back to normal |
| The comfort limits are in the wrong order | *Warm up to* must be above *too cold* and no higher than *too hot*. *Cool down to* must be below *too hot* and no lower than *too cold*. |

## The numbers look wrong

**The solar forecast is too high or too low.** Check the size, tilt and direction of the panels
first. After that, leave it. HECS learns your roof in one to three weeks, hour by hour.

**The house forecast is wrong.** The first week is a guess. If somebody works from home only some
days, or a heat pump runs, it needs longer. Set **Household** to *Away* or *Guests* when it
applies, so that odd days do not teach it the wrong thing.

### The forecast confidence score stays at 0%

At 0% HECS has not learned one finished day of the house yet. The first day counts once it is over.
After that, look at the attribute **Why yesterday was not learned** of the **Forecast confidence
score** sensor, or at the learning text on the HECS dashboard. It says one of these:

- **Too few fully measured hours.** A day needs 20. A meter that drops out, or a solar sensor that
  turns unavailable by day, leaves holes. The text names the sensors with no reading right now.
- **The house was set to Away or Guests.** Set **Household** back to normal.
- **A car or a switched load may have run without a power reading.** Give it a power meter in its
  settings, or a sensor that says whether it charges. HECS needs 12 clear hours a day.

The score grows with the days learned and with how close the forecasts were. It is low in the first
week and needs three weeks to count in full.

### Costs, savings and battery size

**Cost today does not match my bill.** The bill has things that HECS does not know: levies, card
fees, tiers. A demand charge has its own sensor and is not part of Cost today. Check that your
prices include tax. If your meter counts energy bought and sold, choose those counters under
**Configure > Grid meter**, so that HECS uses its figures. Compare a whole month, not one day.

**Estimated solar and battery saving today is negative.** On a day when HECS buys power for
tomorrow, the cost is today and the saving is tomorrow. Look at the month.

**Battery size is smaller than the label.** That is normal. HECS measures what you can really use.

**Battery runs low at is unknown.** The battery lasts through the plan. Reaching the reserve
while power is at its cheapest does not count, because then the plan buys cheap power on purpose.

## It does strange things

**It buys at night although tomorrow is sunny.** The plan already counts tomorrow's sun. Look at
**Plan and reason**. Usually the sun comes after the expensive morning.

**It holds the battery while power is cheap.** It saves the battery for a more expensive hour.

**The battery goes back and forth.** Another program may be sending orders. See
[Run one optimiser](safety.md#run-one-optimiser).

**A pump will not start.** Its status says why: outside its hours, already done, resting, or
switched off by hand. **Back to automatic** clears the last one.

**The air conditioning never runs.** If the house stays comfortable by itself, that is the right
answer. See [House physics](physics.md).

**A special price is gone.** HECS forgets it when it is over. Check the start and end you gave.

**A HECS page looks old after an update, or shows *Configuration error*.** Reload the open page
once. If the error stays, see
[If a phone shows Configuration error](dashboard.md#if-a-phone-shows-configuration-error).

## Start again

- **Settings** can be changed at any time without losing what was learned.
- To forget everything, remove the integration and add it again. This deletes the history as well.

## Report a problem

### Prepare a support file

1. As a Home Assistant administrator, open the **HECS** tab. At the end of the page, expand **Help and diagnostics**. This also works in Watch only.
2. Choose **Prepare support report** soon after the problem. If it is safe to leave the system as it is, collect this **before** reloading HECS. There is no need to start a device or repeat an unsafe action.
3. Review the preview. Choose **Download JSON** for `hecs-support.json`, or select and copy the text if the app cannot download files. The report is a snapshot. Prepare a new one to update it.
4. For a private review, describe the symptom, what you expected, the affected tab or setting and approximately how many minutes before the export it happened. Mention any manual overrides. **Keep the file private.** It contains energy use, rates and charging activity that can reveal a routine. It also holds the hours ahead: expected use, sun, prices and battery level.

HECS never uploads the report. Closing the section clears the preview. You remain responsible for any file you save or text you copy.

### What to look for

| Section | What it tells you |
| --- | --- |
| `status` and `configuration` | Watch only, control permission, battery ownership, active problem categories, basic equipment and limits |
| `sources` and `meters` | Meter roles in configuration order, unit, availability and age since last report, plus combined power in kW. A recent report does not guarantee a correct meter. |
| `log` | Up to 100 HECS warning or error locations and 60 decision samples since setup. Times are seconds before export. A change of decision can add a sample between the regular five-minute samples. Omission counts identify older entries that rolled out. |
| `hours` | The previous 24 closed UTC hours, oldest first. An age of 1 means the last closed hour. Incomplete hours show coverage without presenting missing energy as zero. |
| `cars`, `forecast` and `plan` | Numbered vehicle evidence, tomorrow's estimates and up to 12 upcoming planning intervals. A proposed action does not establish a physical result. |
| `planner_replay` | Everything the last plan was made from, and the whole plan: expected use and sun, prices, battery level and size, and what each car and load still needs, for up to two days ahead. Cars and loads are numbers and the dates are made up. Clock times are real. |
| `battery_test` | The inverter connection and how the battery test went. This part alone is meant for a public page. |

The support log uses severity, module, line and an exception flag. Match the line to the integration version in the file. No raw log text or traceback is included. A blank log can mean there were no warnings since a reload. It says nothing about older events or errors reported only by a different integration.

### Help to reproduce a wrong plan

If the plan looks wrong, the support file lets somebody else run the same plan on their own
computer, with no Home Assistant and no equipment.

1. Prepare the report while the plan still looks wrong. It holds the last plan only.
2. Never put the file in a public issue, a discussion or a chat. It shows your household's
   day. Send it privately, through the
   [private report form](https://github.com/araspa/ewma-hecs/security/advisories/new). Say in
   the first line that it is a planning problem, not a security problem.
3. In a public issue, only describe the problem.

Whoever has the file runs
[`dev/replay_diagnostics.py`](../dev/README.md#replay-a-plan-from-a-support-file) on it.

### If the HECS tab will not open

In **Settings → Devices & services → EWMA + HECS**, use the entry's three-dot menu and **Download diagnostics** if available. Home Assistant adds its own environment details. This is a broader file with partial redaction. If the integration failed to start, check **Settings → System → Logs** for HECS instead. Debug logs may include personal information. Turn debug logging off again when finished.

For a [public issue](https://github.com/araspa/ewma-hecs/issues/new/choose), supply a minimal simulated example, versions and steps to reproduce. Do not attach a real report, debug log, address or live screenshot. See [Privacy](privacy.md#posting-a-bug-report).

Something dangerous, or a security problem? Follow [SECURITY.md](../SECURITY.md) instead.
