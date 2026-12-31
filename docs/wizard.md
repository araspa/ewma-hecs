# The set-up wizard, question by question

The wizard asks about one thing at a time and skips what you do not have. It takes about fifteen
minutes. Have these ready:

- a recent power bill
- the size of your battery and the fastest it can charge (on the data sheet or in its app)
- the size of your solar panels in kW, and roughly which way they face

You can change any answer later with **Configure** on the integration page. HECS controls nothing
until you turn on the **Control** switch.

![The set-up wizard](images/wizard.png)

## 1. What do you have?

Tick **Solar panels**, **a home battery**, both or neither. The later pages change to suit. If you
use the Energy dashboard, the boxes are already ticked correctly.

You add cars, pumps and air conditioning after the wizard.

## 2. Connect your inverter

Shown only if you ticked solar or a battery. HECS can talk to many inverters itself, over your home
network, without any other integration.

| Choice | When |
| --- | --- |
| **Look for inverters on my network** | Try this first. It takes a minute or so, and only reads. Tick the ones that are yours. |
| **Type an address** | The search found nothing, but you know the address. Pick the make if you know it. |
| **Forget a connection** | Shown when something is connected |
| **Continue** | You are done here, or your inverter already works in Home Assistant |

If an inverter asks for a login, the wizard says which one it wants. You can skip it and do it
later.

You do not have to pick again anything a connected inverter reads. The grid and solar pages are
skipped where the connection covers them, and the battery page fills in the size and power. If you
*do* pick a sensor somewhere, your sensor wins.

For SolaX, iStore and others step by step, see [Connect your inverter directly](connect.md).

## 3. Things worth having first

A checklist of helpful extras. Each says **set up** or **not added**, and most that are not added
link to the install page. All of them can wait.

| Extra | What it gives you |
| --- | --- |
| Energy dashboard | The wizard fills in most of your meters |
| Recorder | HECS learns from up to 60 past days on its first start. Every normal installation has it. |
| A weather forecast | Used for temperature if you turn the built-in forecast off |
| Workday | Public holidays count as weekend days for prices, and as a Sunday for learning |
| The phone app | Alerts on your phone |
| Solcast PV Forecast | A second, very good solar forecast |
| Forecast.Solar | Another solar forecast |

If you go and install something, come back to this step and press **Next**. It looks again.

## 4. Grid

The grid meter tells HECS what you buy and sell. It is the one meter HECS must have.

| Question | Where to find the answer |
| --- | --- |
| **One sensor or two?** | *One* if a single number goes positive when you buy and negative when you sell, or the other way round. *Two* if you have separate sensors for buying and selling. With solar or a battery HECS needs both, or the switch below. |
| **Grid power** | A sensor in W or kW from your inverter, smart meter or clamp. A kWh sensor will not do: that is energy, not power. |
| **No power ever goes out to the grid** | Only for separate sensors with none for selling. Turn it on only if your system is set so that nothing goes out. HECS then never sells from the battery. If power goes out without being paid for, pick the sensor instead. |
| **Energy bought, counted by the meter** and **Energy sold, counted by the meter** (optional) | Your meter's running totals in Wh or kWh. HECS then takes the energy you pay for from the meter, so costs come closer to your bill. If there is one total for each rate, choose them all. |
| **House power** (optional) | If your inverter reports what the whole house uses, pick it. Otherwise leave it empty and HECS works it out from the other meters. |

You can pick more than one sensor in each box, for example one for each phase. HECS adds them
up. If one of them goes missing, the total counts as missing, never as zero.

## 5. Solar

| Question | Where to find the answer |
| --- | --- |
| **Solar power** | The power your panels make now, in W or kW. If you have two inverters, pick one sensor for each. |
| **Panel strings** (optional) | Separate sensors for each string or group of panels. With two or more, HECS can tell you when one looks dead or weak. |
| **Most the inverter can give** (optional) | The size on the inverter's label in kW. Panels are often bigger than the inverter, and this stops the forecast promising more than it can deliver. |

## 6. Battery

| Question | Where to find the answer |
| --- | --- |
| **Charge level** | The sensor in percent |
| **One sensor or two?** | As for the grid: one number with plus and minus, or separate charge and discharge |
| **Battery power** | In W or kW |
| **Size** | Usable kWh from the data sheet. With several batteries, type the total. HECS measures the real size later. |
| **Fastest charge** and **Fastest discharge** | In kW. Use the lower of what the battery and the inverter allow. If HECS filled these in from the inverter, they are what the battery allows at that moment, so check them against the data sheet. |
| **Lowest level** | Where your inverter stops discharging. 10 % is common. |
| **Round trip** | How much comes back out of every 100 you put in. Leave it at 90 % if you do not know. HECS measures it. |
| **Wear per kWh, in cents or pence** | What you think a kWh through the battery costs in wear. Leave it at 0 unless you want HECS to use the battery less. |

## 7. Do these numbers look right?

The wizard shows your house as it is now, in words: *buying 1.2 kW, solar making 3.4 kW, battery
filling at 2.0 kW, house using 2.6 kW*.

Take care on this page. Many meters count the opposite way to what you would expect, and every
later figure depends on the answer. Compare the words with your inverter's app.

- If it says you are *selling* but you are *buying*, tick **Swap buying and selling**.
- If it says the battery is *filling* when it is *giving out*, tick **Flip the battery
  direction**.

These boxes show only when one sensor gives both directions. If you picked two sensors, check that
they are not swapped.

When you change a box, the wizard shows the readings again. If the numbers do not add up to a
house that uses power, it says so.

This is easiest to check in daylight, while the battery is charging or discharging. If the battery
is doing nothing, come back later: **Configure**, then **Battery meters and limits**.

## 8. Sun forecast

HECS buys less at night when it expects sun tomorrow.

| Question | Where to find the answer |
| --- | --- |
| **Use the built-in forecast** | Yes, unless you do not want any request to leave your house. It asks Open-Meteo and needs no account. |
| **Other forecasts you have** | Shown if you have any, such as Solcast or Forecast.Solar. Tick as many as you like. HECS scores each one and trusts the good ones more. |
| **Panel size** | In kWp: number of panels times watts each, divided by 1000. Twenty panels of 400 W are 8 kWp. |
| **Tilt** | How steep the panels are. Flat is 0, upright is 90. Most roofs are between 15 and 35. |
| **Direction** | A compass bearing: 0 north, 90 east, 180 south, 270 west. The compass on your phone will do. |
| **I have panels that face another way** | You can enter up to six groups. |

Close is good enough. HECS corrects for your roof within a few weeks, shade included.

You need at least one forecast. See [forecasts](forecasts.md).

## 9. Who controls the battery?

HECS needs a way to tell the battery what to do: the direct connection from step 2, or the
integration for your inverter.

The wizard names what it recognised. Choose the direct connection, a brand, **Something else: I
will choose the actions**, or **Just watch: do not control my battery**.

- If you choose a brand, the next page lists the entities it needs, with a guess for each. If an
  entity does not have the options HECS expects, the wizard says which ones it looked for. That
  usually means the wrong entity was picked.
- If you choose your own actions, the next page has a box for each mode. *Back to normal* must be
  filled in, because that is the way back.
- If your battery is from a different maker to your inverter, such as BYD, LG or Pylontech, choose
  the **inverter** it is wired to, because the inverter does the charging. See
  [BYD batteries](inverters.md#byd-batteries).

See [inverters](inverters.md).

## 10. Your power plan

The savings come from this page, so it is worth getting right. Work from your bill rather than the
advertisement. Prices should include tax if you pay it.

**Who sells you power, and which plan?** Pick your company and plan, or the nearest template.
You can change everything in it. For Amber, Agile Octopus, Tibber and Nord Pool, HECS fills in the
price sensors when that integration is already installed. See
[power plans](power-plans.md#companies-with-prices-that-change).

**Read it from my bill, with an AI.** If Home Assistant has an AI Task entity, you can paste the
text of a bill or of the plan's price page. HECS sends only the price lines, fills in the plan, and
shows it to you on the same page as any other plan. Check every number against the bill.
[Privacy](privacy.md) says what is left out.

**Find my plan in the published plans (Australia).** Australian retailers must publish every
plan with its prices. Pick this, then **Your retailer** and your **Postcode**, then your plan
from the list. HECS fills in the prices and you check them on the next pages. Your postcode stays
on your computer. Western Australia and the Northern Territory are not in the published plans.
On Perth time you get the three Synergy plans here instead, and HECS
[compares them](power-plans.md#western-australia-synergy) by itself. In the settings, the page
also shows what each would have cost on your recorded use. If your power comes from another
company, as in parts of regional Western Australia, type your own prices. In the Northern
Territory, type the prices from your bill.
The choice only appears when Home Assistant's country is Australia. See
[Find your plan](power-plans.md#find-your-plan-australia).

Type prices in cents or pence (24.5), or in dollars, pounds or euros (0.245). Your bill probably
uses the first. The wizard warns you if a price looks a hundred times too big or too small. A price
read from your bill is asked about once: if it is right, press Submit again.

### If the prices are fixed

| Question | Where to find the answer |
| --- | --- |
| **Plan name** | Anything you like |
| **Normal price per kWh** | What a kWh costs outside the special hours below |
| **Feed-in price per kWh** | What you are paid for a kWh you sell, outside special hours. 0 if nothing. |
| **I receive no credit for exported power** | Sets the feed-in price to zero and removes all selling periods, including the template's. Buying prices stay. |
| **Daily charge** | The fixed supply or standing charge for each day |
| **Demand charge per kW per day** (optional) | Only if your bill charges for your highest half hour |
| **Demand window from**, **to**, **Demand days**, **Try to stay under** | Only with a demand charge. 16:00 to 21:00, every day and 2 kW unless you change them. See [demand charges](power-plans.md#demand-charges). |

The wizard then goes through the special periods one at a time:

| Question | Notes |
| --- | --- |
| **Name** | *Peak*, *Off-peak*, *Free power*. It is shown on the dashboard. |
| **Price per kWh** | For this period |
| **From** and **to** | A period can go over midnight, such as 23:00 to 06:00 |
| **Days** | Every day, weekdays or weekends. Public holidays count as weekend if you have Workday. |
| **Buying or selling** | Choose selling for a better feed-in price in some hours |
| **Only in these months** | Leave empty for the whole year. Pick months for summer and winter prices. |
| **Daily limit (kWh)** (optional) | For free or cheap power with a cap each day. See [daily limits](power-plans.md#daily-limits-on-free-or-cheap-power). |
| **Price after the limit** (optional) | Only with a limit. Empty means your normal price. |
| **My plan does not have this period** | For a period in the template that your plan lacks |
| **Add another period after this one** | If your plan has more |

If two periods overlap, the first in the list wins.

### If the prices change every day

| Question | Notes |
| --- | --- |
| **Price now** | The sensor with your buying price. HECS also reads the list of coming prices if the sensor has one. |
| **Feed-in price now** (optional) | The same for selling |
| **Extra per kWh** (optional) | Network charges, fees and tax that the sensor does not include |
| **Plan in the steps of my price** | For prices that change every 5 or 15 minutes. The battery plan then follows each change instead of the half-hour average. Appliances still run at least half an hour. Off unless you turn it on, and not used with a demand charge. |
| **Normal price per kWh** | Used when the sensor has no price |
| **Feed-in price per kWh** and **Daily charge** | As above |
| **Demand charge** and its window (optional) | As above |

See [power plans](power-plans.md).

## 11. Your house

Everything on this page is optional, and each answer makes the plan a little better. The questions
are in folded sections; open the ones you need.

| Question | Why it is asked |
| --- | --- |
| **Weather** | Used for temperature and the sky when the built-in forecast is off or not answering. In Australia the wizard suggests the Bureau of Meteorology integration. |
| **Use the built-in forecast** | Asked here only if you have no solar, and off until you turn it on. It asks Open-Meteo for the weather and sends your location, rounded to about a kilometre. |
| **Outdoor temperature** | Heating and cooling are a big part of most homes. Your own sensor is better than a forecast. |
| **Indoor temperature** | Needed for the air conditioning advice. If you pick several rooms, HECS uses the average. |
| **Workday** | Knows your public holidays |
| **Who is home** | A person, a group, a zone, a yes/no sensor or an on/off helper. HECS does not start the air conditioning in an empty house. |
| **Storm warning** | A yes/no sensor. While it is on, HECS keeps the battery at the storm reserve. |
| **Smoke and gas alarms** | Yes/no sensors. While any of them is on, HECS does not start the air conditioning and stops what it started, so smoke is not pushed through the house. A sensor that is unavailable blocks nothing. |
| **Is the grid on** (optional) | A sensor or switch that shows a grid outage. While it says the grid is off, HECS starts no car or appliance and stops car charging that it started. This is not backup protection. See [grid outage sensor](safety.md#grid-outage-sensor). |
| **The state that means the grid is off** | Only with the sensor above. Usually `off` or `on`. A text sensor can have several words of its own, separated by commas. |
| **Most you may take from the grid** | In kW. Your main breaker in amps times 230, divided by 1000, times 3 if you have three phases. A 63 A single-phase breaker is about 14 kW. Go a little lower. |
| **Most you may send to the grid** | In kW. Many networks allow 5 kW. Your installer's paperwork says. |
| **Export limit sensor** | Only if your network changes the limit during the day (flexible exports). A sensor or number in W, kW or MW. HECS uses the lower of this and the number above, and the number alone when the sensor is unavailable. If the sensor gives no reading and you typed no number, HECS stops selling and **Repairs** says why. A sensor in any other unit, such as %, is left out and **Repairs** says so. |
| **Watch only (monitoring mode)** | HECS measures, learns, plans and scores, and never controls anything. Use it when Amber SmartShift, the battery's own app or another program runs the battery. See [how it learns](how-it-learns.md#watch-only-monitoring-mode). |
| **Weather warnings** | Warning sensors from your weather service. HECS reads the words and keeps the storm reserve when a warning names a storm. See [storm watch](safety.md#storm-watch). |
| **Forecast for strong wind** | A weather service with an hourly forecast. Gusts of 90 km/h or more, thunderstorms or hail in the next 36 hours also count as a storm. |
| **Setting that limits selling** | The inverter's own export limit, as a number HECS can change. Only needed for the next question. See [export limits](inverters.md#export-limits). |
| **Stop selling when the price to sell is below zero** | HECS sets the limit to 0, checks for two minutes that selling stops, and puts your value back after. Needs **Control** on. See [negative prices](safety.md#negative-prices). |
| **Skip for now** | Goes on with none of the answers on this page, except **Watch only** and **Use the built-in forecast**. Those two stay as you set them, on or off. |

Under **Configure** this page also has **Look from** and **Look until**, the hours in which HECS
looks for the house's always-on use. They are whole hours, 1 to 5 unless you change them, and must
be at least three hours apart on the same day. After a change the figure starts again and needs
three days.

Anything you skip here, or on the alerts page, can be set later under **Configure**.

## 12. Alerts

| Question | Notes |
| --- | --- |
| **Who to tell** | Phones, or anything else that can be notified. If you pick nobody, messages go to the notifications panel in Home Assistant. Press **Send a test alert** on the HECS device to try it. |
| **Topics** | Safety, money, battery, cars, loads, reports and advice. All but loads are on at first. See below. |
| **Quiet from** and **quiet until** | 21:30 to 06:30 unless you change it. Messages in quiet hours wait and arrive together in the morning. Urgent safety messages do not wait. Use the same time twice for no quiet hours. |
| **Evening report at** | 20:00 unless you change it. A short report on the day: sun, use, cost and the battery. Needs the reports topic. |
| **Skip for now** | Goes on with no phone: messages stay in Home Assistant's notifications, with the alerts marked *On if skipped* below. |

Two more answers are only under **Configure**:

- **About what**: the finer list of alerts below. Each kind also needs its topic.
- **Plug-in reminder at**: 19:30 unless you change it. If a car has a charge planned and is not
  plugged in by then, HECS reminds you.

A new house hears every kind of alert below except *Sun will be thrown away*, and the topics
decide what is sent.

| Alert | When it comes | On if skipped |
| --- | --- | --- |
| **Something is wrong** | A problem has lasted half an hour. Again every six hours until it is fixed. | Yes |
| **Battery will run low tonight** | In the three hours before sunset, if no charge is planned in time | Yes |
| **Car** | Charged, not charging when it should, going to miss its ready-by time, or still low and not plugged in at the plug-in reminder time. Also: sun is being sold while the car is home, low and unplugged, at most once a day; and at 20:45, a car in solar mode with no spare sun in the forecast before tomorrow night. | Yes |
| **Panels** | A string looks dead or weak | Yes |
| **High use** | More than 4 kW for five minutes after sunset, with the battery under half full and power not cheap | No |
| **An appliance has finished** | With what the run used and cost | No |
| **Morning summary** | 07:00 | No |
| **Night summary** | The evening report, at **Evening report at** (20:00 unless you change it) | No |
| **Sun will be thrown away** | The plan expects to lose 2 kWh or more of sun today because selling is limited or stopped, an hour or more before it starts. Once a day. | No |

| Topic | What it covers | On at first |
| --- | --- | --- |
| **Safety** | Alarms, faults, a reading that stopped, the battery test, a storm watch and HECS stepping aside | Yes |
| **Money** | Cheap and dear power, power below zero, sun thrown away, more left on at night | Yes |
| **Battery** | Running low | Yes |
| **Cars** | Plug in, charged, not ready in time, the car's charge limit, a charger with no power | Yes |
| **Loads** | An appliance has finished, hot water heating on sun, the pool pump | No |
| **Reports** | The evening report, what the plan would have saved | Yes |
| **Advice** | One tip a week at most, each tip only once, none in the first week | Yes |

A house set up before topics existed keeps hearing what it heard before: its old list of alerts
still decides. [Automations](automations.md#messages) says how messages are sent.

## 13. AI second opinion (optional)

**Skip and use local forecasts** is the default. HECS runs the full local plan without an AI
account. An extra forecast might catch an unusual day. When there is enough data, this page shows
how the measured solar and demand errors have changed. A lower error may still leave the bill
unchanged.

You can choose an AI Task already in Home Assistant, or open a provider setup guide. Follow the
link in a separate tab, set up the integration in Home Assistant and choose **Return and check for
AI tasks**. You can skip from the guide.

Testing the task sends a fictional example and may incur a fee. Allow recurring forecasts only
after you have read what is sent and the request limits. Calendar access, nightly reviews and
forecast adjustments each have their own settings. You can open **Configure > AI second opinion**
at any time.

See [provider setup, permissions and the cost comparison](ai-comparison.md).

## After the wizard

The integration page has buttons to add:

- **a car** or charger. See [cars and chargers](chargers.md).
- **something that can run on spare sun**: pool pump, hot water, air conditioning or anything on
  a switch. See [loads](loads.md).
- **an appliance** whose running cost you want to know, such as a washing machine on a smart
  plug. It needs only a name and a power sensor.
- **a plan to compare** with yours. It asks the same questions as step 10.

Then [make the dashboard and the control card](dashboard.md), read [safety](safety.md), and let
HECS learn.

## Learning mode

HECS starts in learning mode and controls nothing until you turn it on. Selling battery power is a
separate switch, also off.

The **Mode** sensor shows where it is:

| Mode | Meaning |
| --- | --- |
| **Learning** | It watches, learns and says what it would do. It counts down the days. |
| **Ready for control** | 7 days learned, 3 days watched, nothing wrong. Turn on **Control** when you like. |
| **In control** | **Control** is on |
| **Watching only** | **Watch only** is on, so **Control** stays off |

The countdown is advice and locks nothing. You can turn **Control** on sooner, and off again at
any time. [How it learns](how-it-learns.md#learning-mode) has more.

## Changing your answers

**Settings > Devices & services > EWMA + HECS > Configure** opens a menu with each part on its
own, including **Phase monitoring**, which the wizard does not ask about. The first choice is for
solar or a battery added since. After you change the grid or battery meters, HECS shows the live
readings again.

To change a car, a load, an appliance or a comparison plan, use the three-dot menu beside it on
the integration page.

### What solar and battery cost

This is optional and is not asked by the wizard. **Configure**, then **What solar and battery
cost** appears once you have solar or a battery. Fill in what you paid and the day each started to
work, in your own currency. If you paid one price for both, use **One sum for solar and battery**.

**Solar savings before HECS** and **Battery savings before HECS** are for what had been saved
before HECS began to measure. Leave them empty if you do not know. That time is then shown as not
measured. HECS only counts them when the start day is before its first measured day.

HECS adds a **paid off** sensor for each sum, with what is saved and left, and about which month
the cost is met. It reads **Unknown** until a day has been measured. Empty a cost to stop. See
[how it is worked out](maths-and-physics.md#paid-off).

### Who gets the spare sun

Spare sun is what the panels make and the house does not need. **Configure**, then **Who gets
the spare sun** puts everything that can use it in a line. The choice is in the menu once there
are two things to put in order.

The first in line takes what it can use, the next gets the rest, and so on down the list. What
nobody takes is sold.

The default priority applies until you choose a different order:

1. The home battery
2. The cars. One that is charging already goes first, then the emptiest.
3. Everything else, in the order you added it

To set your own order, pick who is first, second, third and so on. Anything you put ahead of the
home battery takes the sun before the battery fills. Tick **Go back to the usual order** to
forget your order. A car you add later joins the line after the last car, and anything else
joins at the end.

With a battery, three more answers set how it hands over:

| Answer | Usual | What it does |
|---|---|---|
| **Home battery keeps all the sun up to** | 80 % | Below this level the battery takes all the spare sun it can use. Whatever comes after it waits. |
| **Home battery hands over all of it from** | 95 % | Between the two levels the next in line gets a growing part, so a car comes on gently. Type the same number twice to hand over in one step. |
| **Hand over sooner on a sunny day** | On | When the rest of today's sun will easily fill the battery, the handover starts at 30 %. |

- A battery that cannot take all the sun holds nothing back. The part it cannot use goes down
  the line within a minute. Every quarter of an hour HECS offers the battery a little more for
  a few minutes, to see whether it can take more by now.
- With a hungry car beside it, the battery fills more slowly near the top, because it is
  sharing. Set both levels higher if you want the battery full sooner.
- The order also guides the plan. A car set to **Ready by a set time**, or a load set
  to **Enough every day, at the best time**, that is ahead of the battery is given
  its time slots first, and may be planned on sun the battery would otherwise store.

The **Spare sun now** sensor has two attributes: **Order**, the names in the order in use, and
**Home battery hands over**, from 0 to 100 %.
