# Power plans

HECS plans from the prices you give it, so have your bill to hand when you enter them.

> Check every rate and time window against the current contract. Some templates
> include prices, while others supply only the hours.

## Find your plan (Australia)

In Australia, every retailer must publish its plans, with every price, under the Consumer Data
Right, and the government comparison site uses the same data. HECS can read it with no
account and no key.

1. In the wizard, at **Your power plan**, pick **Find my plan in the published plans
   (Australia)**. This choice only appears when Home Assistant's country is Australia.
2. Pick **Your retailer** and type your **Postcode**.
3. Pick your plan from the ones on offer at your postcode. The name is on your bill.
4. HECS fills in the prices. Check each one against your bill on the next pages.

How it works and what it leaves out:

- Your postcode never leaves your house. HECS downloads the retailer's whole list of plans and
  looks for your postcode on your own computer. See [Privacy](privacy.md#what-leaves-your-house).
- It asks for three things: the list of retailers, your retailer's list of plans, and the one plan
  you picked. Nothing is fetched before you pick **Find my plan**.
- Buying prices and the daily charge are published without GST. HECS adds the 10 %.
- Western Australia and the Northern Territory are not in the published plans. On Perth time,
  **Find my plan** shows the [three Synergy plans](#western-australia-synergy) instead and fetches
  nothing. In the Northern Territory, type the prices from your bill. A home on Eucla time also
  gets the Synergy page, but HECS does not compare those plans for it.
- Some plans have parts HECS does not fill in, such as a controlled load or a demand charge. HECS
  says so in a note above the prices. A published demand charge is not filled in for you: type it
  yourself, see [Demand charges](#demand-charges). It cannot count a controlled load.
- If the lookup fails, HECS says so and you can type the prices yourself.

The same choice is there when you add a plan to compare, and under **Configure**.

## Templates

On **Your prices**, select **I receive no credit for exported power** if your provider pays
nothing for exports. HECS sets the feed-in price to zero and removes all selling periods
from that plan. You can still review, change and add buying periods. To update an existing
plan, open **Configure**, choose **Power plan and prices**, then **The plan I have now**.

The box starts unchecked. Saving a plan with the box checked stores the zero price and
removes the selling periods. If you receive credit only at certain hours, leave it
unchecked, enter zero for the normal feed-in price and keep those selling periods.

### Anywhere

| Template | What it fills in |
| --- | --- |
| **One price all day** | Nothing. |
| **I will type the hours myself** | Nothing. You add each period. |
| **Peak and off-peak** | Peak 15:00 to 21:00, off-peak 22:00 to 07:00. Change the hours to yours. |
| **Free midday power** | Free 11:00 to 14:00, peak 15:00 to 21:00 |
| **Live prices** | Prices from a sensor. [See below](#live-prices). |

### Companies with prices that change

Pick the company in the wizard. If its integration is installed, HECS fills in the price
sensors; check them before you go on. Otherwise the wizard asks you to pick the sensors.

| Template | Integration it looks for |
| --- | --- |
| **Amber Electric** | Amber Electric, built into Home Assistant. [More below](#amber-electric). |
| **Agile Octopus** | Octopus Energy (HACS) |
| **Tibber** | Tibber, built into Home Assistant |
| **Nord Pool spot price** | Nord Pool |

If your company is not in the list, pick **Live prices** and choose the sensor yourself.

### Western Australia: Synergy

Template rates include GST. Energy rates are in cents per kWh and supply charges are in cents per day.

| Plan | Cheap | Peak | Overnight | Other hours | Daily charge |
| --- | --- | --- | --- | --- | --- |
| **EV Add-On** | 8.852 (09:00 to 15:00) | 55.3253 (15:00 to 21:00) | 19.9172 (23:00 to 06:00) | 24.3431 | 132.7806 |
| **Midday Saver** | 8.852 (09:00 to 15:00) | 55.3253 (15:00 to 21:00) | | 24.3431 | 132.7806 |
| **Home Plan (A1)** | | | | 33.2621 all day | 119.2419 |

All three templates start with a buyback price of 10 cents from 15:00 to 21:00 and 2 cents
at other times. Check your buyback agreement before saving. Selecting **I receive no credit
for exported power** also removes the *Evening buyback* period. For a different agreement,
enter the feed-in price and export periods that apply to you.

**Which one is cheapest for you?** On Perth time, HECS compares all three by itself, also when
you typed your own plan by hand. The answer is in the **Cheapest power plan** sensor and on the
**Costs** tab. Open the sensor to see the cost on each plan, or run the `hecs.compare_plans`
action. HECS needs one full day of recorded use first. The costs are an estimate from your past
use, not a promise of your next bill. Before you switch, ask Synergy whether your home can have
the plan. See [Would another plan be cheaper?](#would-another-plan-be-cheaper)

You can also see these costs in **Configure**: choose **Power plan and prices**, then **Find my
plan in the published plans (Australia)**. Close the page if you only wanted to look.

**Not with Synergy?** In regional Western Australia your power may come from another company with
other prices. Then these templates and their costs may not fit your home. Type the prices from
your bill instead.

### Other Australian states: free midday power

Since 1 July 2026, the **Solar Sharer** offer gives homes with a smart meter three free hours in
the middle of the day in New South Wales, south-east Queensland and South Australia. You have to
ask for it. Victoria has its own version, the **Midday Power Saver**, from 1 October 2026.

| Where | Name | Free hours |
| --- | --- | --- |
| New South Wales, south-east Queensland | Solar Sharer | 11:00 to 14:00 |
| South Australia | Solar Sharer | 12:00 to 15:00 |
| Victoria | Midday Power Saver | 11:00 to 14:00 |

A controlled load tariff (a separately metered hot water system) is not free in those hours.

Use the **Free midday power** template and change the hours for South Australia.
In Victoria, also add a period from 14:00 to 16:00 with its own price, and start the peak at 16:00,
not 15:00.

**The free power has a daily limit of 24 kWh.** Enter it, as below, or HECS takes everything in
those hours as free. The template does not set it for you.

Read more: [Energy Bill Guide](https://energybillguide.com.au/free-electricity/),
[SolarQuotes](https://www.solarquotes.com.au/blog/regulator-details-solar-sharer-offer/).

### United Kingdom: Octopus Energy

| Template | Hours filled in |
| --- | --- |
| **Octopus Go** | Off-peak 00:30 to 05:30 |
| **Intelligent Octopus Go** | Off-peak 23:30 to 05:30 |
| **Cosy Octopus** | Cheap 04:00 to 07:00, 13:00 to 16:00 and 22:00 to 00:00. Peak 16:00 to 19:00. |
| **Octopus Flux** | Cheap 02:00 to 05:00, peak 16:00 to 19:00, for buying and for selling |

Type your own prices: they depend on your region.

- **Intelligent Octopus Go** can add extra cheap slots when Octopus decides to charge your car.
  HECS does not know about those slots. You can tell it with
  [a price event](automations.md#tell-hecs-about-a-special-price).
- If Octopus controls your car's charging, set that car to **Off** in HECS, so that only one of
  them controls it.
- For **Agile Octopus**, use live prices.

## Live prices

Use this if your price changes every hour, half hour, or 5 or 15 minutes. HECS does not contact
your power company. It gets the prices from an integration you already have.

Pick the entity that shows the price now. HECS also looks through its attributes for a list of
coming prices with start times, and uses that for the plan. Without such a list, HECS only knows
the price now and uses your normal price for the hours ahead.

| Integration | What to pick |
| --- | --- |
| **Amber Electric** | The forecast sensor for general use. For selling, the feed-in forecast. |
| **Octopus Energy** (HACS) | The event entity for the *current day rates*. It may be disabled at first: enable it on the device page. |
| **Nord Pool** (HACS version) | The price sensor. It carries today's and tomorrow's prices. |
| **ENTSO-e Transparency Platform** (HACS) | The sensor that has a *prices* attribute |
| **Nord Pool** (built into Home Assistant) | The current price sensor of your area |
| **Tibber** (built into Home Assistant) | The electricity price sensor of your home |
| **Localvolts** (HACS) | The costs sensor, and the earnings sensor for selling |

- **Nord Pool and Tibber built into Home Assistant** have no list of coming prices on the sensor.
  HECS asks those integrations for the list itself, once an hour. You only pick the sensor.
- Prices in cents, pence or öre, and prices for each MWh, are converted for you.
- Check whether the price includes tax and network charges. If not, put them in **Extra per
  kWh**.
- The plan uses the average price of each half hour. If your price changes every 5 or 15 minutes,
  you can turn on **Plan in the steps of my price**, which is off until you do. The battery plan
  then follows each change. Appliances still run at least half an hour. It is not used with a
  demand charge.
- Negative prices work, so the plan can fill the battery when you are paid to take power.

If the price sensor goes missing, HECS uses your normal price and tells you.

HECS also keeps a record of
[how far out the price forecast is](forecasts.md#how-far-out-the-live-price-forecast-is). It is
for you to read and changes nothing.

### Amber Electric

Amber's price changes every 5 minutes, and the prices ahead are forecasts. This is what HECS
does with them:

- HECS asks Amber's integration for the coming prices every minute. It uses Amber's *advanced
  price* forecast where Amber gives one, because it is usually closer than the plain forecast.
- The price now comes from Amber's current price sensor, not from the forecast sensor. The
  forecast sensor shows the *next* interval, which can be very different on a spiky day.
- Each half hour of the plan uses the time-weighted average of the 5-minute prices inside it.
  A 5-minute spike counts for 5 minutes, not for the whole half hour.
- While Amber says the demand window is on, HECS does not charge the battery
  from the grid and does not hold it. The battery runs the house instead. A charge you asked for
  yourself still runs. This needs Home Assistant's own Amber Electric integration.
- If the demand window sensor stops answering, HECS uses its last answer for 15 minutes. After
  that, and also 15 minutes after a restart when the sensor never answered, HECS starts no
  planned charge from the grid and does not hold the battery until the sensor answers again. It
  ends one that is running. A charge you asked for yourself, storm watch and a special price
  go on. If you asked for a battery level by a set time, planned holds go on, but HECS does not
  buy for it until the sensor answers. Health names the sensor. If your plan has no demand
  window, disable that sensor in Home Assistant.
- If no fresh prices come from Amber's integration for 15 minutes, HECS goes back to the list on
  the forecast sensor. If Amber's price sensors give no price for 15 minutes, HECS drops the old
  prices, uses your normal price and tells you. Until a price is back, it starts no planned
  charge from the grid, no planned hold and no sale by itself, and ends one that is running.
  What you ask for yourself and storm watch still work. If you asked for a battery level by a set
  time, planned holds go on. If only the price to sell is missing, HECS sells nothing by itself,
  buys nothing for a sale, and Health says so.

**Amber SmartShift and HECS must not both run the battery.** On a Sigenergy system, turning on
remote EMS for Home Assistant turns SmartShift off, and the other way round. Choose one:

- Let HECS control the battery and turn SmartShift off, or
- Keep SmartShift and set HECS to **Watch only** under *Your house*. HECS then plans, scores and
  compares, and the plan score tells you how well SmartShift did.

Amber does not sell in Western Australia. In WA, use a Synergy template.

## Demand charges

Some plans charge for your highest half hour of buying in a set window each month, at so much per
kW per day. One bad half hour, such as the oven, the kettle and a car at 6 pm, sets the fee for
the whole month.

Tell HECS about it on the price page of your plan:

| Question | Default | Meaning |
| --- | --- | --- |
| **Demand charge per kW per day** | Empty | The price from your bill, in the same unit as your other prices. Empty means none. |
| **Demand window from**, **to** | 16:00 to 21:00 | The hours in which the charge is measured |
| **Demand days** | Every day | Every day, weekdays or weekends. Public holidays count as weekend if you have Workday. |
| **Try to stay under** | 2 kW | Any half hour under this is fine, even early in the month |

HECS then:

- plans the battery with the cost of a new high in the window, so it keeps buying low there
- measures every half hour in the window. **Highest half hour this month** shows the peak in kW,
  and **Demand charge this month** shows what it costs: the peak times the price times the days
  in the month. Both are unknown until the first half hour of the month is measured
- pauses cars and flexible loads it started when a half hour is heading for a new high, and says
  *Paused: this half hour is close to the month's highest*. **Charge now**, air conditioning, a
  **Run now** and anything you switched by hand are never paused
- lets a car draw only the room left in the half hour

Settings that do not work, such as a price below zero, are refused in the
form. If saved settings stop making sense, HECS does not track the charge and **Health** says so.

A limit to know about: the planner can only choose inverter modes, so on a demand tariff the
battery covers whole half hours or none. It cannot shave just the top off a peak. Your own use
in the window still counts, and HECS cannot stop the oven.

The demand charge is part of your own plan. A plan you add to compare has no demand charge.

## Daily limits on free or cheap power

Some plans give a free or cheap price for the first so many kWh of a day. Example: 0c from 11:00
to 14:00 for the first 24 kWh, then your normal price.

Go to **Configure > Power plan and prices**. On the page of that price period, fill in:

- **Daily limit (kWh).** Above 0 and at most 1000. Empty means no limit.
- **Price after the limit.** Empty means your normal price, the one that applies outside every
  period.

How HECS counts it:

- Only power you buy counts. The house, the battery and the cars share the limit.
- A limit belongs to one day, midnight to midnight by your clock. A period from 22:00 to 02:00
  counts what you buy before midnight on one day, and after midnight on the next.
- Periods with the same name share one limit for the day. Different names have their own.
- A special price, such as a free session, does not use the limit.
- Selling has no limit. Live prices have no limit.

The **Price** sensor has a `daily_limits` attribute with the kWh used and left today. After the
limit, the price it shows is the price after the limit.

If Home Assistant restarts, or a meter stops reporting during the period, HECS does not know all
you used. `used_kwh` is then the least you bought, and `all_measured` is `false`. To be careful,
HECS takes it that the missed time used its share of the limit. So it may treat you as past the
limit a little early.

The plan is worked out by trying a few ways to share the limit between half hours and keeping
the cheapest. It is never dearer than a plan that ignores the limit. It may not be the very best.
Money for past days uses the limit as your plan has it now.

## What HECS cannot model

| Your plan has | What happens |
| --- | --- |
| **Tiers** (the first 10 kWh cheaper, the rest dearer) | Use the price you pay for the last kWh of a normal day |
| **Limits by month or bill** on free or cheap power | Ignored. A daily limit can be entered. |
| **Discounts for paying on time** | Type the price after the discount if you always get it |

The plan will still be sensible. The money shown will be a little off.

## Cheap power

HECS calls power *cheap* when its price is in the lowest fifth between the cheapest and the
dearest price of the next 24 hours. The **Power is cheap now** sensor shows it, and you can use it in
your own automations. On a flat price, nothing is ever cheap.

## Special prices for a day

Some companies offer a free hour or a saving session. Tell HECS about it with an action and it
plans around it. See [automations](automations.md#tell-hecs-about-a-special-price).

## Would another plan be cheaper?

1. On the integration page, press the button to add a plan to compare. It asks the same
   questions as the wizard.
2. Add as many as you like. When two plans have the same name, the second is shown as *Name (2)*.
3. The **Cheapest power plan** sensor shows the best one for the last 30 days. Open it to see them all.

The sensor stays on your own plan unless another plan would have cost less by more than 2 % of
your cost and by more than 1.00 in your currency. A smaller gap can turn around next month, so it
is no reason to switch. The `switch_would_save` attribute shows what the cheapest other plan would
have saved, even when the gap is too small to name that plan.

Until every hour of one day, from midnight to midnight, is recorded, the sensor is unknown and `waiting_note` says why.
After that, `days_compared` shows how many full days the costs rest on. A few days say little
about a whole month.

HECS also adds some plans by itself. It knows the checked plans of some companies. If your house is in
their area (it reads the time zone in Home Assistant's settings), they are compared without you
adding them. Today that is the three Synergy plans for houses on Perth time. They are marked
`added_by_hecs`. A plan with the same name as one of yours is not added twice.

Automatic comparisons use the import prices and daily charge from each template, with the
fixed feed-in price and export periods you configured on your own plan. To compare an offer
with different buyback terms, add it yourself and enter those terms.

HECS takes what you really bought and sold in each hour and prices it on each plan. It does
not guess how you would change your habits. On a new plan HECS would charge at different
times, so the real saving is often better than shown.

With a battery, HECS also shows the better case. `battery_retimed_best_case` is what the same
30 days would have cost on that plan if the battery had charged and emptied at the best times for
that plan's prices, with the sun and the use that really came. It is a best case: no plan reaches
it every day. The true cost on that plan is between the two numbers. Live-price plans you are not
on have no recorded prices, so they show no best case. Your own
plan shows no best case when it has a demand charge, because HECS cannot tell how high the peak
would have been.

On your own plan, hours with a special price count at the price you paid. Other plans keep their
normal price there.

If your own plan has live prices, HECS compares it with the real prices it recorded in each hour. When
it does not have those prices, as for a live-price plan that you do not have yet, it says that the plan
cannot be compared instead of guessing.

For a longer look back, use the `hecs.compare_plans` action with up to 365 days.
