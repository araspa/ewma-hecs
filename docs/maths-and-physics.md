# Maths and physics

These are the sums HECS uses, with made-up round numbers. EWMA is how it learns and HECS is how
it decides. Money is written in cents here, but the same sums work in any currency.

Each part starts with the plain version and a worked example. The parts headed "Why" go further
and assume some school maths. You can skip those and still follow the rest. A test works out the
examples with the real code, so if the code changes and this page does not, the test fails.

For the forecasting methods, see [how it learns](how-it-learns.md). For how to check a savings
claim, see the [energy model](energy-model.md).

## The average that learns

EWMA means exponentially weighted moving average: newer readings count more than older ones.
Each reading moves the figure by a share of the gap. That share is called alpha. For house use
in each hour of the day alpha is 1/7. Other learners have their own.

```
new figure = old figure + alpha x (reading - old figure)
weight used = the larger of alpha and 1 / (readings so far + 1)
```

**Example.** The figure for an hour is 700 Wh and today it used 1400 Wh. The new figure is
800 Wh.

The first reading is taken as it is. The next few count as a plain average, within the same
limit on one step. In one step an hour's figure can fall by a fifth at most and can at most
triple, so 1000 Wh cannot drop below 800 Wh after one odd day. Before anything is learned, HECS
assumes 18 kWh a day, which is 750 Wh each hour.

Workdays have 24 hourly figures, and so do weekends together with holidays. Every weekday also
has its own 24. That weekday's figures get more say as they learn: after 4 Mondays they have
half the say on a Monday, and after 12 they have three quarters.

A day is learned once it is over. At least 20 of its hours must be good, 12 of them clear, and it must
not have been set to Away or Guests for more than an hour. Heating and cooling use is taken off
before the hourly figures learn, and added back for the forecast. For the forecast, Away plans
on 0.6 of the usual use and Guests on 1.25 times the usual use.

If today runs above or below the forecast, HECS can carry part of that into the rest of the day,
once this has proven better on your house. An AI forecast can also move the plan's figures, but
only if you switch that on and it has proven closer.

A reading that is not a number, or is out of range, is thrown away. A missing meter is not
counted as 0: that stretch is left empty. The exception is a solar sensor that sleeps at night,
which counts as 0.

### Why an average that forgets

Write the rule out for many readings and each one turns out to have its own weight. The reading
from *j* steps ago counts for

```math
w_j = \alpha\,(1-\alpha)^{j}
```

With alpha at 1/7 a reading loses half its say after about 4.5 newer ones, and about a third of it
is left after 7. Nothing old has to be stored: one number carries the whole history.

Alpha is a trade. If readings scatter around a steady level with variance σ², the learned figure
still scatters with

```math
\operatorname{Var} = \frac{\alpha}{2-\alpha}\,\sigma^2
```

At 1/7 that is σ²/13, as steady as a plain average of the last 13 readings. A smaller alpha would
be steadier still, and slower to notice the new fridge. This assumes one day's error says nothing
about the next, which is only roughly true of a house.

The second line of the rule above deals with the start. With weight 1/(n + 1) the average is an
exact plain mean, so the starting guess drops out instead of lingering for weeks. The limit on one
step is the only thing that can hold it back.

HECS keeps the usual size of its error beside every figure. It scores a reading against the old
figure before learning from it. The other way round, every forecast would look better than it is.

**What this leaves out.** HECS allows for heat, cold, holidays and days you mark as Away or
Guests. It cannot know any other reason why a day was different.

## Power and energy

kW is power, the speed at which energy moves. kWh is energy, which is power added up over time.
HECS assumes power changes evenly between two readings (a straight line, which is a
simplification) and splits it at the turn of the hour.

```
energy (kWh) = average power (kW) x time (seconds) / 3600
```

**Example.** Power is 2 kW, then 4 kW, 180 seconds apart. That is 3 kW on average, so 0.15 kWh.

A gap longer than 180 seconds adds nothing. An hour is learned from only if 55 minutes of it
were measured.

### When the meter has its own counter

Many meters count kWh themselves, and that counter misses nothing. Under **Configure**, next to
your grid power sensor, you can pick the sensors that count what you bought and sold. HECS then uses
both: the power readings say when the energy moved, and the counter says how much.

```
correction (kWh) = what the counter moved - what the power readings added up to
```

The correction goes into the hour being measured, so it is priced at about the right time. It waits
if it would push that hour below zero. A counter that goes away, starts again at zero or is far from
the power readings corrects nothing, because then it is more likely to be the wrong sensor than the
right answer.

**What this leaves out.** Without a counter, anything that switches on and off between two readings
is not seen.

## What your house used

What comes in at your switchboard has to go somewhere. A meter that shows one way as plus and
the other as minus is split into two numbers that are never negative, such as bought and sold.
With no usable house meter, HECS works out the house use from the other meters.

```
house kW = solar + bought + battery out - sold - battery in        (never below 0)
own use kWh = house kWh - car kWh - controlled load kWh            (never below 0)
```

**Example.** Solar makes 5 kW, nothing is bought, 2 kW is sold and 1 kW goes into the battery.
That leaves 2 kW for the house.

**Example.** An hour used 5 kWh. A car took 3 of those and a pool pump took 1, so the house's own
use is 1 kWh.

Only cars HECS can start or time, and appliances it controls, are taken off. Air conditioning
stays in. An hour is not learned if car or appliance power went unseen for more than 2 minutes.

**What this leaves out.** Losses the meters do not see are counted as house use. A car or heater
HECS does not control looks like ordinary house use.

## Always-on use

This is the fridge, the router and everything on standby. HECS looks from 1 am to 5 am, unless
you choose other hours under **Always-on use** in the settings. Each night counts its second
lowest hour, and needs at least 3 hours. The figure is the median (the middle value) of the last
7 nights. None is shown until there are 3.

```
kWh a year = watts x 8.76
```

**Example.** An always-on figure of 100 W is 876 kWh a year.

What a car or load that HECS only watches used is taken off first, as its own power meter reads
it. An hour is skipped if that use is not known for all of it, for example when a car with a
plug sensor but no power meter charges. It is also skipped if those meters show more than the
whole house used. Air conditioners stay in the figure. A rise is flagged when it is a fifth or
more, and at least 30 W, above the three weeks before.

### Use that follows the weather

Heating rises in a straight line below some outside temperature, and cooling above one:

```
heating in kW = slope x degrees below the start
```

HECS looks at how the use changes from one night to the next, not at the use itself. Something new
that is left on lifts all later nights alike, so it changes only one of those steps and does not
bend the line. The slope is the weighted median of all steps, each divided by its change in degrees.
HECS tries each whole degree from 8 to 20 °C as the start for heating and from 16 to 26 °C for
cooling, and keeps the one that explains the steps best. The line counts only with at least 10 steps,
more than 2 W a degree, and a slope at least 4 times its own uncertainty.

**Example.** Last week was 6 °C at night and the house used 440 W. The three weeks before were 12 °C
and 320 W. That looks like 120 W more. With a slope of 20 W a degree below 16 °C, the heater took
200 W last week and 80 W before. Without it both are 240 W, so nothing new is left on.

For [heating and cooling without a meter](how-it-learns.md#heating-and-cooling-without-a-meter) the
same is done with whole days. The cost of a day is the heating or cooling in kWh, times what the
house paid for grid power that day, divided by all kWh the house itself used. Your own sun and the
battery count as free, so the cost is a careful one.

**What this leaves out.** It cannot say which appliance it is. Something that runs through all of
those hours counts too.

## The battery

The round trip is how much you get back of what you put in. HECS assumes the loss splits evenly
between going in and coming out, which is a simplification. The round trip is 90% unless you set
another, or a measured one is confirmed.

```
one-way = square root of round trip
energy after (kWh) = energy before + kWh fed in x one-way - kWh given out / one-way
floor (kWh) = size x reserve percent / 100
```

**Example.** A 10 kWh battery with an 81% round trip keeps 90% each way. Feed in 2 kWh and 1.8 kWh
is stored. About 1.6 kWh of that comes back to the house. With a 10% reserve, the last 1 kWh is
not used.

The reserve starts at your lowest level and is never under 5%. You can raise it. Speed is held to
your charge and discharge kW, which are 3 kW until you set them. A measured slow-down near full is
used, with one limit for each 5% of charge. Wear is a price per kWh taken out, and is 0 until you
set it.

HECS can measure size and round trip from long charge and discharge runs. Your own figures are
used until enough runs agree.

```
usable size (kWh) = square root of (kWh to fill x kWh got back)
round trip = kWh got back / kWh to fill
```

**Example.** 12 kWh to fill and 10 kWh back gives about 11 kWh of usable size and 83%.

### Why the square roots

A meter outside the battery sees only what goes in and what comes out. Call the true size *U* and
the share kept each way *η*. Filling an empty battery takes *U*/*η*. Emptying it gives back *U* x *η*.

```math
\sqrt{\frac{U}{\eta}\cdot U\eta}=U
\qquad
\frac{U\eta}{U/\eta}=\eta^{2}
```

Multiply the two and the loss cancels. Divide them and the size cancels. That is how two meter
readings give both the size and the round trip without opening the battery. It holds exactly only if
the loss is the same both ways, which is the simplification above.

### The safety margin

HECS keeps a little more than the plan strictly needs. Buying a bit too much overnight costs the gap
between the cheap price and what the energy is worth later. Running out at the peak costs the whole
dear price. The two mistakes do not cost the same, so aiming for exactly enough is the wrong aim.

The margin grows by 7% of the battery after a night that came within 2 points of the
reserve, and by 3.5% within 6 points. Only hours when power was not at its cheapest count, or all
hours if there is one price. It shrinks by 1.2% after 5 calm nights, no sooner than 14 nights
after a rise, and stays between 5% and 35%. The plan holds this extra energy for the hours when
buying it back would cost most.

**What this leaves out.** Heat, age and standby drain. Wear is a flat price per kWh.

## Charging a car

```
charger kW = amps x volts x phases / 1000
spare kW = sold - bought - battery out + grid charging
           + cars and loads HECS is running + sun into battery
kWh from the wall = percent to add / 100 x car battery kWh / 0.9
```

The usual settings are 230 V (one phase to neutral, not 400 V), one phase, and 6 to 32 A.

**Example.** 10 A is 2.3 kW. Spare power is turned into whole amps, rounded down, so 3 kW is 13 A.

**Example.** To add 45% to a 60 kWh car takes 30 kWh from the wall, allowing 10% lost in charging.

The spare figure is the total. Buying, or draining the battery, makes it smaller. With the usual
order the home battery takes its part first. Between two battery levels the car's share grows
evenly. With levels of 80% and 100%, a battery at 90% hands over half.

A car starts after 90 seconds of enough sun, and not within 10 minutes of a stop, or
20 minutes when clouds stopped it less than an hour after its last stop. "Enough" means the
lowest current in full. You can lower that to a quarter, and the rest then comes from the grid or
the battery. On spare sun the current moves at most every 45 seconds, up to 4 A up or 6 A down.
On bought power there is no step limit: it goes to what the breaker limit allows. When a reading
shows the limit is passed, the current is lowered without waiting. This is not a safety device,
and with no limit given HECS assumes 100 kW.

Charging stops after 5 minutes short of sun, or sooner if it is badly short. Planned charging goes
in the cheapest half hours, where spare sun costs what you would have sold it for.

**What this leaves out.** The way a car slows down near a full battery.

## Sun

With the Open-Meteo forecast, HECS works out panel power from sunlight, air temperature and wind.
Each half hour of any forecast is capped by your inverter's size, if you give it.

```
kW = sunlight (W/m2) / 1000 x panel size (kWp) x 0.82 x heat factor
heat factor = 1 - 0.004 x (panel temperature C - 25), between 0.75 and 1
```

HECS estimates the panel temperature from the weather. Sun heats the glass and wind cools it:

```
panel temperature C = air temperature C + 0.03125 x sunlight (W/m2) x (1 - 0.025 x wind (m/s))
```

W/m2 is the sunlight on each square metre (bright sun is about 1000). kWp is the panels' rated
power, and 0.82 allows for everyday losses.

**Example.** 800 W/m2 on 5 kWp of panels that are at 50 °C gives about 3 kW. On a still day the air
only has to be 25 °C for that: the sun adds the other 25. The heat takes a tenth off the power,
which is why a cool, clear spring day can beat a hot one in January.

Every forecast source is scored: what you made divided by what it said. A source that said 20 kWh
on days you made 16 kWh is scaled by 0.8. This can cut a forecast to 35% of its figure, but raise
it by only 5%. Sources that have been more accurate get more say. A day when the panels were held
back cannot mark a source down.

What the panels do now bends the next hours, and fades with time. At half of what was expected,
the forecast two hours ahead is multiplied by about 0.8. HECS also learns hours of shade, and how
far to lean towards the poor forecast. Sun that the house, the battery and the export limit cannot
take is counted as lost. That includes sun held back while HECS stops selling at a price below
zero, which it does only if you switch it on.

**What this leaves out.** There is no 3D model of your roof. Shade is learned by hour of day only.

## Heat

Expected house use grows on hot and cold days. A degree-hour is one degree past the line for one
hour. The figures start at 0.05 kWh per degree-hour and learn from your own days.

```
extra kW = cooling figure x outside degrees above 24 C + heating figure x outside degrees below 16 C
```

**Example.** With a cooling figure of 0.1, an hour at 34 °C outside adds 1 kWh.

For heating and cooling ahead of time, HECS has a small model of the house with the air
conditioning off.

```
degrees per hour = k x (outside C - inside C) + g x sun (0 to 1)
change over h hours = degrees per hour x (1 - e ^ (-k x h)) / k
```

k is how leaky the house is and g is how much the sun warms it. Both are learned. The second line
assumes that the outside temperature and the sun stay the same over those hours; e is the number
2.718. 1/k is the time constant: with no sun and a steady outside temperature, about 63% of the
gap to outside closes in that many hours.

**Example.** With k at 0.05, 35 °C outside, 25 °C inside and no sun, the house warms by 0.5 degrees an
hour at first, and by a little less than 1 degree in 2 hours.

### Why the curve bends

A warm house loses heat to a cold night at a rate that depends on the gap between them. As the gap
closes, the loss slows. With no air conditioning the inside temperature *T* follows

```math
\frac{dT}{dt}=k\,(T_{out}-T)+g\,s
```

where *s* is the sun from 0 to 1. For steady weather this can be solved exactly. The second line of
the sum above is that solution. A straight line would do for ten minutes, but over an evening it
would send the house past the outside temperature, which cannot happen.

Turn the same equation around and it says how long the house takes to move *D* degrees when it
starts out at *v* degrees an hour:

```math
t=-\frac{1}{k}\ln\left(1-\frac{kD}{v}\right)
```

When *kD* is as big as *v* the logarithm has no answer. The house would never get there in that
weather, and HECS says the target cannot be reached.

### How it learns k and g

Every stretch with the air conditioning off gives one equation with two unknowns. One stretch cannot
settle both, but a warm night (no sun, so only *k*) and a clear cold day (lots of sun) pull them
apart. HECS solves for the pair that fits all the stretches best, using least squares, and gives
older stretches less weight:

```math
\min_{k,\,g}\;\sum_{i}0.998^{\,n-i}\left(r_i-k\,\Delta_i-g\,s_i\right)^2
```

*r* is the measured change per hour and *Δ* is the average gap to outside over that stretch. The sum
is kept up to date one stretch at a time, so no history has to be stored for it. A change of more
than 3 degrees an hour is thrown away: that is an open door, not physics.

The model is used only after 48 observations, and only if it beats guessing "no change".

**What this leaves out.** The air conditioning is planned with one temperature for the whole house.
Rooms you pick get their own half-hour forecast, to look at only. Hot water is an appliance with a
run time, not a tank of heat.

## Money

Each piece of energy is priced at the price in force when it moved. The daily charge counts every
day from the first to the last day with readings, even a day with none.

```
estimated energy bill = bought kWh x buy price - sold kWh x sell price + daily charge x days
demand charge = rate per kW per day x highest kW x days in the month
```

**Example.** In one day you buy 10 kWh at 30 cents a kWh, sell 5 kWh at 5 cents a kWh and pay a daily
charge of 100 cents. The bill is 375 cents.

A demand charge is a fee on your highest half-hour average of bought power inside set hours. HECS
always measures in blocks of 30 minutes, so a price plan with another block is not covered. A
block counts only if 90% of it was measured. Inside a block each reading is held until the next.

**Example.** A rate of 30 cents per kW per day, a highest half hour of 5 kW and a month of 30 days
cost 4500 cents.

The demand charge is shown by itself, and is added only to your own price plan when plans are
compared. In the demand hours HECS tries to keep each half hour under the month's highest so far,
or under a figure you set (2 kW unless changed), whichever is higher. When a half hour is heading
over, HECS pauses car charging and the appliances it controls. It does not pause air conditioning,
or a car on **Charge now**.

"Without solar" and "without battery" are worked out, not metered, and leave demand charges out.
Other price plans are priced on the grid use you already had, without moving your habits. HECS also
shows a best case with the battery timed again for a plan, where it can price one.

A price period can have a daily limit. The first kWh of the day up to the limit cost the period's
price, the rest the price after it:

```
cost of a period in a day = kWh up to the limit x period price + kWh past it x price after
```

**Example.** A limit of 24 kWh, free, then 30 cents. Buying 40 kWh in the period costs 16 x 30 =
480 cents.

Past days, the bill without solar or battery, and other price plans each count their own use of
the limit, in time order.

### Why a demand charge is awkward

Energy costs add up, one half hour at a time. A demand charge does not. It is set by the single worst
half hour of the month. Once that half hour has happened, any other one up to the same height adds
nothing to the charge. A planner that looks at one half hour at a time cannot see this.

HECS plans it several times instead. Each time it lets the month's high rise to a different level,
adds the demand charge for that level once, and then keeps the cheapest of the plans.

**What this leaves out.** Tiered prices over a month or a bill. Your retailer's bill is the one that
counts.

### Paid off

The saving of a day is the same figure as the saving sensors use:

```
saved            = bill without solar or battery - bill as paid
saved by battery = bill without a battery - bill as paid
saved by solar   = saved - saved by battery
paid off         = (saved before HECS + saved on each day since the start) / cost
```

It counts energy bought and feed-in credit. The daily charge is the same in both bills, so it drops
out. Demand charges, battery wear, upkeep, loan interest and what the money could have earned
elsewhere are not counted. A day keeps the money of the prices it had when it was written down.

The month in which the cost is met is a forecast. Each month of the year saves what a measured day
of that month saved on average. A month needs 20 measured days to speak for itself. A month with
fewer counts like the weakest month that has them. HECS then walks forward from today until what is
left has been saved.

```
a year = sum over the 12 months of (saving a day in that month x days in it)
```

**Example.** January to March are measured: 3 a day in January and February, 1 a day in March. The
other nine months count at 1 a day, so a year is 484.

No month is named before 90 days are measured, when a year would save nothing, or when it is more
than 50 years away. A day counts as measured when 95% of it was read. The share of a part-read day
is added to the total, but the day is shown as not measured and does not set any rate.

**What this leaves out.** Time before HECS began to measure, unless you type what was saved then.
If only sunny months are measured, the month named is likely too early. Panels and batteries age,
and prices change.

### This year and last

A day is compared only when 95% of it was measured, both this year and on the same date last year.
29 February has no partner and is left out. Energy cost is what was bought less what was sold,
without the daily charge and demand charges.

For the rest of the year HECS takes the measured days of the same months last year, at least 20 in
each month that is left. It then looks at the last thirteen months: how much did a day of that month
differ from a year before? It needs three such months.

```
as last year = sum over the months left of (last year's amount a day x days left in it)
low  = as last year + smallest change a day (or 0 if all rose) x days left
high = as last year + largest change a day (or 0 if all fell) x days left
```

**Example.** 100 days are left. Last year those months bought 10 kWh a day. Three months differed
from the year before by -1, 0 and +2 kWh a day. The range is 900 to 1200 kWh.

It is not a probability. A new car, a colder winter or a new price can put the year outside it.

## The plan

HECS plans half hours, usually 36 hours ahead. It looks 48 hours ahead only with peak protection
on, a fixed-price plan and enough solar forecast. It makes the plan again every 5 minutes and takes
only the first step. The current half hour is 60% the average of the last 15 minutes and 40% what
was learned.

In each step it can use the battery, hold it, or charge it at one third, two thirds or full power.
It sells from the battery only if you switch that on. Charging from the grid has its own switch,
which is on at first. HECS only does what your inverter can do. It plans the battery, books cars and
appliances into cheap half hours, then plans the battery again around them.

```
cost = kWh bought x buy price - kWh sold x sell price + kWh from battery x wear price
```

HECS makes this cost as small as it can. It also counts a small margin on buying and selling, and
penalties for passing the breaker limit, for a missed charge level, for time below the storm
reserve while a storm warning is on, and for a new monthly peak. Energy left at the end counts in
its favour, at the cheapest buy price in the plan after the loss on the way out.

With a daily limit, HECS also shares the limit between the half hours in a few ways, plans each,
and keeps the plan that costs least when the limit is counted properly. One of the ways ignores the
limit, so the kept plan is never worse than that.

It starts at the far end and works back, and finds the best move at each of 41 battery levels. This
is called dynamic programming.

### Why it works backwards

Say *V* is the least the rest of the plan can cost, starting from half hour *t* with *E* kWh in the
battery. If the best answer for the next half hour is already known, this one is easy: try each move,
add its cost to the best that can follow, and keep the smallest.

```math
V_t(E)=\min_{a}\left[\,c_t(E,a)+V_{t+1}(E')\,\right]
```

*a* is the move, *c* is what it costs in this half hour, and *E'* is what the battery holds after it.
This is Bellman's equation, from the 1950s. Between two of the 41 levels HECS draws a straight line.

The end needs a value too, or the plan would run the battery flat in its last half hour. Each kWh
left is worth the cheapest price in the plan, less the loss on the way out:

```math
V_{end}(E)=-\,p_{min}\;\eta\;E
```

Working backwards is what keeps this small enough to run at home every five minutes. 36 hours is 72 half hours. With
five moves in each, trying every combination would take 5^72 plans, a number with 51 digits. Working
back takes 72 x 41 x 5 sums for a day, so about 44,000 for the three days HECS looks at.

*V* also answers a question people ask: what is a stored kWh worth right now? It is how much *V*
falls when the battery holds one more kWh. That is the slope of *V* at the present level. The **Value of a
stored kWh** sensor shows that slope, held to the best price still to come.

### When buying pays

To save money, it buys when:

```
round trip x (later price - wear) > price now + margin
```

Prices, wear and margin are per kWh. The margin is 1 cent (0.01 of your currency). It is more in
the last hour before the price goes up, up to 3 cents.

**Example.** The round trip is 81%, power is 10 cents now and 30 cents later, and wear is 5 cents.
The left side is about 20 cents and the right side is 11, so it buys. If the later price is 18 cents,
the left side is about 10 and does not beat 11, so this sum says no.

The plan costs three days and averages them: one with less sun and more use than forecast, one as
forecast, and one with more sun and less use. At the start the middle one counts four times as much
as each of the others.

```
spread = error figure x square root of 3
```

The error figure says how far off forecasts usually are. It is 1.25 times the usual miss, kept
between 5% and 35%, and taken as 25% until 5 days are scored.

**Example.** A sun forecast of 10 kWh with an error figure of 20% gives days of about 6.5 kWh, 10 kWh
and 13.5 kWh.

### Why three days, and why those three

The future is a spread of days, not one day. Averaging over hundreds of made-up days would be slow,
so HECS uses three that stand in for all of them. If the forecast error follows a bell curve with
spread *σ*, the three days sit at

```math
-\sqrt{3}\,\sigma,\quad 0,\quad +\sqrt{3}\,\sigma
\qquad\text{with weights}\qquad
\tfrac{1}{6},\quad\tfrac{2}{3},\quad\tfrac{1}{6}
```

Those numbers are not a matter of taste. They are the three points that give the same average and
the same spread as the bell curve. They also match its fourth moment, which measures how often it
strays far from the middle. The method is called Gauss-Hermite quadrature. The 1.25 comes from the same curve: its spread is about 1.25
times its average miss.

The costs of the three days are averaged before a move is chosen, because the battery has to act
without knowing which one is coming. This is where a little extra gets bought. On the good day it
costs a few cents. On the poor day it saves a dear evening. **Protect against peak prices**, which is
off at first, asks the same question of your own last two weeks. That sum is in the
[energy model](energy-model.md#optional-peak-protection).

After a day that lost clearly more than it had to, HECS moves the weight on the poor day a little,
between 0.6 and 1.6 times.

In its plan HECS never goes past the reserve, the battery's power, the export limit or, for charging
from the grid, the breaker limit. House use over the breaker limit, or a missed charge level, is a
very heavy cost rather than a wall.

Each night, if no hour is missing, the day is planned again with what really happened, and your real
day is scored against it. Days when HECS ran the battery are counted apart from the others.

```
score = 100 x (no-planning cost - your cost) / (no-planning cost - perfect cost)
```

"No planning" means sun first, then battery, then grid. The score is kept between 0 and 100. When
planning could not change the cost by 1 cent, as on a flat price, there is no score.

**Example.** No planning costs 500 cents, a perfect plan 300 cents and your day 350 cents. That scores 75.

A replay of past weeks also knows the real sun and use. Its figure is an upper bound: the most the
plan could have saved, not a promise.

### Prices that change inside the half hour

Some price plans change every 5 or 15 minutes. HECS uses the average of the half hour unless you turn
on **Plan in the steps of my price**. The battery plan then follows each price. Appliances are still
booked for at least half an hour, and a plan with a demand charge keeps half-hour steps.

**What this leaves out.** Inside each of the three days, the plan treats that day's weather as known,
so it is a little surer of itself than it should be. Planning again every five minutes makes up for
part of that. Real errors do not follow a bell curve exactly. Each phase of a three-phase house is
not planned on its own. And a simulation is not a bill.
