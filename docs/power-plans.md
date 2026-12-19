# Power plans

HECS can only be as clever as the prices you give it. Ten minutes with your bill is the best
thing you can do for it.

> **Only the Synergy prices were checked against a real bill**, and even those can change. The
> other templates know the hours and ask you for the prices. Hours change too. Always compare
> with your own bill.

## Templates

### Anywhere

| Template | What it fills in |
| --- | --- |
| **Flat price** | Nothing. One price all day. |
| **My own plan** | Nothing. You add each period. |
| **Peak and off-peak** | Peak 15:00 to 21:00, off-peak 22:00 to 07:00. Change the hours to yours. |
| **Free midday power** | Free 11:00 to 14:00, peak 15:00 to 21:00 |
| **Live prices** | Prices from a sensor. [See below](#live-prices). |

### Companies with prices that change

Pick the company in the wizard. If its integration is already installed, HECS fills in the price
sensors for you. Check them, then go on. If it is not installed, the wizard asks you to pick the
sensors yourself.

| Template | Integration it looks for |
| --- | --- |
| **Amber Electric** | Amber Electric, built into Home Assistant. [More below](#amber-electric). |
| **Agile Octopus** | Octopus Energy (HACS) |
| **Tibber** | Tibber, built into Home Assistant |
| **Nord Pool spot price** | Nord Pool |

If your company is not in the list, pick **Live prices** and choose the sensor yourself.

### Western Australia: Synergy

Prices in cents per kWh, including GST, from a real bill.

| Plan | Cheap | Peak | Overnight | Other hours | Daily charge |
| --- | --- | --- | --- | --- | --- |
| **EV Add-On** | 8.852 (09:00 to 15:00) | 55.3253 (15:00 to 21:00) | 19.9172 (23:00 to 06:00) | 24.3431 | 132.7806 |
| **Midday Saver** | 8.852 (09:00 to 15:00) | 55.3253 (15:00 to 21:00) | | 24.3431 | 132.7806 |
| **Home Plan (A1)** | | | | 33.2621 all day | 119.2419 |

All three include the buyback price of 10 cents from 15:00 to 21:00 and 2.25 cents at other
times. Not everybody is on that buyback scheme. If you are not, remove the *Evening buyback*
period and type your own feed-in price.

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

**The free power has a daily limit of 24 kWh. HECS does not know about limits.** It plans as if
everything in those hours is free. A big battery and a car together can go past the limit. If
that happens to you, lower the car's highest amps, or leave the car in *Solar* mode.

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
- If Octopus controls your car's charging, set that car to **Off** in HECS. Otherwise the two
  will argue.
- For **Agile Octopus**, use live prices.

## Live prices

Use this if your price changes every half hour or hour. HECS does not contact your power company.
It gets the prices from an integration you already have.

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
- Negative prices work. HECS is happy to be paid to fill the battery.

If the price sensor goes missing, HECS uses your normal price and tells you.

### Amber Electric

Amber's price changes every 5 minutes, and the half hour after that is a forecast. HECS keeps up
with it:

- **Every minute** HECS asks Amber's integration for the coming prices. Amber's own forecast
  (*advanced price*) is used where Amber gives one, because it is usually closer than the plain
  forecast.
- **The price now** comes from Amber's current price sensor, not from the forecast sensor. The
  forecast sensor shows the *next* interval, which can be very different on a spiky day.
- **Each half hour of the plan** uses the time-weighted average of the 5-minute prices inside it.
  A 5-minute spike counts for 5 minutes, not for the whole half hour.
- **Demand window.** While Amber says the demand window is on, HECS does not charge the battery
  from the grid and does not hold it. The battery runs the house instead. A charge you asked for
  yourself still runs.
- If no fresh prices come from Amber's integration for 15 minutes, HECS goes back to the list on
  the forecast sensor. If that sensor goes missing too, it uses your normal price and tells you.

**Amber SmartShift and HECS must not both run the battery.** On a Sigenergy system, turning on
remote EMS for Home Assistant turns SmartShift off, and the other way round. Choose one:

- Let HECS control the battery and turn SmartShift off, or
- Keep SmartShift and set HECS to **Watch only** under *Your house*. HECS then plans, scores and
  compares, and the plan score tells you how well SmartShift did.

Amber does not sell in Western Australia. In WA, use a Synergy template.

## What HECS cannot model

| Your plan has | What happens |
| --- | --- |
| **Demand charges** (a fee for your highest half hour) | HECS does not know, and charging the battery fast could raise that fee. Set a low **most you may take from the grid** to keep peaks down. |
| **Tiers** (the first 10 kWh cheaper, the rest dearer) | Use the price you pay for the last kWh of a normal day |
| **Daily limits** on free or cheap power | Ignored. See above. |
| **Discounts for paying on time** | Type the price after the discount if you always get it |

The plan will still be sensible. The money shown will be a little off.

## Cheap power

HECS calls power *cheap* when its price is in the lowest fifth between the cheapest and the
dearest price of the next 24 hours. The **Power is cheap now** sensor shows it, and you can use it in
your own automations. On a flat price, nothing is ever cheap.

## Special prices for a day

Some companies offer a free hour or a saving session. Tell HECS with one action and it plans
around it. See [automations](automations.md#tell-hecs-about-a-special-price).

## Would another plan be cheaper?

1. On the integration page, press the button to add a plan to compare. It asks the same
   questions as the wizard.
2. Add as many as you like.
3. The **Cheapest power plan** sensor shows the best one for the last 30 days. Open it to see them all.

The sensor stays on your own plan unless another plan would have cost less by more than 2 % of
your cost and by more than 1.00 in your currency. A smaller gap can turn around next month, so it
is no reason to switch. The `switch_would_save` attribute shows what the cheapest other plan would
have saved, even when the gap is too small to name it.

**Plans HECS adds by itself.** HECS knows the checked plans of some companies. If your house is in
their area (it reads the time zone in Home Assistant's settings), they are compared without you
adding them. Today that is the three Synergy plans for houses on Perth time. They are marked
`added_by_hecs`. A plan with the same name as one of yours is not added twice.

HECS takes what you really bought and sold in each hour and prices it on each plan. It does
**not** guess how you would change your habits. On a new plan HECS would charge at different
times, so the real saving is often better than shown.

**With a battery, HECS also shows the better case.** `battery_retimed_best_case` is what the same
30 days would have cost on that plan if the battery had charged and emptied at the best times for
that plan's prices, with the sun and the use that really came. It is a best case: no plan reaches
it every day. The true cost on that plan is between the two numbers. Live-price plans you are not
on have no recorded prices, so they show no best case.

If your own plan has live prices, HECS compares it with the real prices it recorded in each hour. When
it does not have those prices, as for a live-price plan that you do not have yet, it says that the plan
cannot be compared instead of guessing.

For a longer look back, use the `hecs.compare_plans` action with up to 365 days.
