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
ask for it. Victoria has a similar offer from 1 October 2026.

| Where | Free hours |
| --- | --- |
| New South Wales, south-east Queensland, Victoria | 11:00 to 14:00 |
| South Australia | 12:00 to 15:00 |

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

HECS takes what you really bought and sold in each hour and prices it on each plan. It does
**not** guess how you would change your habits. On a new plan HECS would charge at different
times, so the real saving is often better than shown.

If your own plan has live prices, HECS compares it with the real prices it recorded in each hour. When
it does not have those prices, as for a live-price plan that you do not have yet, it says that the plan
cannot be compared instead of guessing.

For a longer look back, use the `hecs.compare_plans` action with up to 365 days.
