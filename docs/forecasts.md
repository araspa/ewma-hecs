# Forecasts

HECS needs to know two things about tomorrow: how much sun there will be, and how hot or cold it
will be.

## The built-in forecast

HECS asks [Open-Meteo](https://open-meteo.com) for the sunlight that will land on your panels,
given their tilt and direction, and for the outdoor temperature. It turns that into kWh for your
roof. Nothing to install, no account, no key.

It asks once an hour. If Open-Meteo has a problem, HECS tries again after a quarter of an hour and
keeps using the last good forecast.

The data is by [Open-Meteo.com](https://open-meteo.com), under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). It is free for non-commercial use. Your position is rounded to about one kilometre before it is sent. See
[privacy](privacy.md).

Nothing is sent until you have agreed. With solar, you choose **Use the built-in forecast** on the
**Sun forecast** page, where it is already on when the page opens. Without solar, turn it on under
**Your house**.

### Getting it close on day one

| Setting | Tip |
| --- | --- |
| **Panel size** | Panels times watts. Do not use the inverter's size here. |
| **Tilt** | Same as the roof, unless they stand on frames |
| **Direction** | 0 north, 90 east, 180 south, 270 west. In Australia most panels face about 0, in Europe about 180. |
| **More panels** | One group for each direction. East and west on one roof are two groups. |
| **Most the inverter can give** | Put it in the solar step. Without it, summer middays are promised too high. |

## Adding more forecasts

Any integration that can give a solar forecast to Home Assistant's Energy dashboard can give it to
HECS. Two common ones:

- **Solcast PV Forecast**, through HACS. Very good, and free for home use with an account.
- **Forecast.Solar**, built into Home Assistant.

Install it, then go to **Configure > Panels and solar forecast** and tick it. If you have one entry for each group
of panels, tick them all. HECS adds entries of the same integration together and treats them as
one forecast.

You do not need more than the built-in one. But two or three forecasts that are wrong in different
ways are better together than any one of them.

## How HECS uses them

Every morning before 7 HECS writes down what each forecast says about the day. Every night it
compares that with what your panels made.

- **Correction.** A forecast that always promises too much is turned down by that much from then
  on. If it starts being wrong by a lot, the correction learns faster.
- **Trust.** Forecasts that have been close lately count for more in the mix.
- **Shade.** Trees and chimneys take the same hours every day. HECS learns the shape of your day
  and moves the energy to the right hours.
- **Fair scoring.** When the battery is full and the grid takes no more, your panels make less than
  they could. Those days do not count against the forecast.

You can see it all in the attributes of the **Solar forecast today** sensor: for each forecast, its
correction, how much say it has in the mix and how many days it has been scored. **Solar forecast error** shows how far off the
mix has been.

### How much to trust the sun

A forecast gives a middle figure and a poor-day figure. HECS plans for a poor, an expected and a good day at once. It also keeps one
careful figure between the middle and the poor one, tuned each night so that the real sun beats it
on about four days in five. When that figure moves, the sun in all three days moves by the same
share.
**Solar forecast hit rate** shows how often that happened over the last 30 days. See
[How it learns](how-it-learns.md#how-careful-to-be-with-the-sun).

### Sun the selling limit throws away

If your grid connection has a selling limit, a sunny day can make more than the house, the
battery and the grid can take. The rest is lost. The plan knows this, so it keeps room in the
battery for that sun and counts it as free.

**Forecast solar curtailment remaining today** shows the kWh the plan expects to lose today. Its
attributes give tomorrow's figure and the hours when it happens. It needs solar and a battery.

Hours in which HECS stops selling because it would cost you money count too: that sun is not made.

### How far out the live price forecast is

On a plan with live prices, HECS notes what the forecast said for each coming half hour about 1,
3, 6, 12 and 24 hours ahead. It compares that with the price that then applied. For each of these
it keeps the typical error, which way the forecast leans and the number of half hours compared.
Buying and selling are kept apart. A plus lean means the forecast was too high.

This is for you to read. It changes nothing in the plan or in what HECS does.

- A price that is away or out of date, and your fallback price, are never compared.
- Figures show after 48 half hours. The count shows from the start.
- A price spike counts, but one half hour can weigh at most 5 times the typical error, or 0.10
  per kWh when that is more.

The sensor is **Price forecast error**. It is switched off to begin with. Turn it on in the
device's list of entities. Its value is the typical error of the price to buy about 3 hours
ahead, and its attributes hold the rest. The support report has the same numbers. Fixed plans
have no such record.

## If there is no forecast

If every forecast fails or is turned off, HECS uses what your panels made at each hour over the
last week. That is worse, and it tells you about it.

If the sun forecast ends before the plan does, the reason of the plan says so. HECS does not guess
the missing hours: the plan counts no sun there.

## Temperature

HECS uses your own outdoor sensor for now, and the built-in forecast for the hours ahead. If you
turn the built-in forecast off, or Open-Meteo stops answering, it uses the weather entity you
picked under **Your house**. With neither, HECS still plans, but it cannot see a heatwave coming
and the air conditioning advice does not work well.

### In Australia: the Bureau of Meteorology

If your Home Assistant is set to Australia, the
wizard's list of things worth having names the *Bureau of Meteorology* integration from HACS, with
a link. Install it, then pick its weather entity under **Your house**.

HECS reads two things from it, hour by hour:

- **the temperature**, for the heating and cooling part of the plan
- **the sky**, as a word such as *sunny*, *partly cloudy* or *rainy*. HECS turns the word into a
  rough share of full sun, for the sun through your windows in [house physics](physics.md). It is
  not used for what your panels will make. That still needs a solar forecast.

Any other weather entity works the same way: Met.no, which comes with Home Assistant, your own
weather station, or your country's service.
