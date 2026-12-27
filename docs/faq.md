# Questions

## Before you start

**What do EWMA and HECS stand for?**
EWMA is *exponentially weighted moving average*, the kind of average HECS learns with. HECS is
*home energy control system*, the part that plans and decides.

**Do I need solar?**
No. A battery with cheap and expensive hours is enough. So is a car or a pool pump.

**Do I need a battery?**
No. Without one, HECS still shares spare sun between cars and loads, finds cheap hours, counts
money and tells you when to run things.

**I have a battery and no solar. Is that worth it?**
Yes, if your prices change through the day. HECS buys in the cheap hours to cover the dear ones,
when the gap is bigger than the battery's losses.

**I only have a grid meter. Is it any use?**
Yes, for costs, price periods, comparing plans and cheap hours.

**My pool pump or air conditioning has no smart switch. Only an energy meter.**
HECS watches it, counts its hours and tells you when to run it.
[Loads](loads.md#only-an-energy-meter) shows how.

**I have a BYD battery. Which brand do I pick?**
The inverter it is wired to. See [BYD batteries](inverters.md#byd-batteries).

**Does it work with my inverter?**
If Home Assistant can read it, HECS can read it. HECS can also
[connect to many makes itself](connect.md), SolaX and iStore among them. Controlling it is
another matter. [Inverters](inverters.md) has the list, and says honestly what has been tested.

**Which countries?**
Any. You type your own prices, in your own currency. [Power plans](power-plans.md) covers the
common types.

**What computer do I need?**
Anything that runs Home Assistant well. HECS has no heavy software inside.

**Does it need the internet?**
For the forecast, and for **Find my plan**, live prices or an AI second opinion if you use them.
Without it, HECS keeps the last forecast for a while. HECS has no account and no tracking. The
weather forecast gets your position rounded to about a kilometre. An AI gets your energy figures,
and calendar event names or bill lines if you give it those. See [privacy](privacy.md).

**What does it cost?**
Nothing for personal use at home. [PolyForm Noncommercial 1.0.0](../LICENSE)
is the only public licence the author now offers for their work from v1.0.0
onward. For a paid installation or other commercial use outside the licence,
ask for written permission first. See [NOTICE](../NOTICE) and the
[AI policy](../AI_POLICY.md).

## How it thinks

**What does EWMA mean?**
A moving average that trusts recent days more than old ones.
[How it learns](how-it-learns.md) explains it with a picture.

**Is it artificial intelligence?**
No. It is averages, physics and a careful search for the cheapest path. You can read all of it. You
can ask an AI for a second opinion on tomorrow. Its guess moves the forecast only if you allow
it and only while it is the better guesser, and it never controls the battery.

**How long before it is good?**
It works on the first day with reasonable guesses. Give it one to three weeks to know your roof and
your habits, and a year to see every season.

**How much will I save?**
That depends on your prices, battery and sun, and nobody can promise a number. **Estimated solar and battery saving today**
compares with the same house without solar or a battery. **Missed this month** shows what you paid above
the cheapest price of each day. Part of that is use that cannot move, so it is not money you could
have saved in full.

**Why does it do nothing so often?**
Because the normal mode of a battery is already good. HECS steps in when something is clearly
better, and it leaves a margin for mistakes.

**Does it know my weekends are different?**
Yes. It learns each of the seven days on its own. A new day borrows from the workday or weekend
pattern until it has been seen a few times. With the Workday integration, a public holiday
counts as a Sunday.

**How long would the battery last in a blackout?**
The **Backup time left** sensor says how many hours the battery would carry the house at the use
right now. Cars are left out, and so are loads HECS can switch, such as a pool pump or hot water,
because they can wait. Air-con is counted. Only a battery with backup wiring keeps the lights on.

**Does it wear out the battery?**
Every kilowatt hour through a battery costs a little of its life. Set a cost for wear in the
battery settings, and HECS only moves energy when it earns more than that.

## Living with it

**What is learning mode?**
How HECS starts. It watches, learns and says what it would do, and controls nothing. The **Mode**
sensor says *Ready for control* after 7 learned days and 3 days of watching. Then you turn on
**Control**, or sooner if you are happy.

**How do I know it can really steer my battery?**
Press **Test the battery control** on the HECS device, after dark if you can. It asks the battery
to hold and then charge for two minutes each. It also tries selling, but only if you allow selling
and the battery level is recent. It checks each step on the meters and puts everything back. The
test does not run in **Watch only**. Then **Try control for 24 hours** turns **Control** on for one day only. See
[the battery test](safety.md#the-battery-test).

**Why does it say it stepped aside?**
Something else charged or sold from the battery, or the battery ignored HECS three times in a day.
HECS then only watches for a day. Find what else steers the battery, then press **Take control
back**. See [safety](safety.md#when-something-else-steers-the-battery).

**If the battery is full, does it cool the house early?**
With spare sun, yes. From the battery, no: the energy keeps better in the battery than in the
walls. [House physics](physics.md#where-the-battery-fits-in) explains it.

**Can the car charge before the home battery?**
Yes. The usual order is the home battery, then the cars, then everything else, with a gentle
handover from 80 % to 95 %. You can put them in any order and move the two levels. See
[Who gets the spare sun](wizard.md#who-gets-the-spare-sun).

**Can I still press the buttons myself?**
Yes. If you switch something on, HECS leaves it on. If you switch off something it started, it
stays off for the day. **Back to automatic** gives everything back to HECS.

**What if the power goes out?**
Your inverter handles that, as it always did. HECS can keep a reserve for it, and more when a storm
is coming. It can read your weather warnings and wind forecast itself. See
[storm watch](safety.md#storm-watch).

**What if Home Assistant stops?**
On a normal shutdown HECS gives the battery back first. After a crash it depends on your inverter.
Please read [Safety](safety.md#the-one-thing-to-check-a-crash).

**Can I use it beside Predbat, EMHASS or evcc?**
Only one of them may control the battery. HECS can run in learning mode beside the others for as long
as you like, which is a good way to compare.

**Can I use it beside Amber SmartShift or my battery's own app?**
Yes, in **Watch only** (monitoring mode, under *Your house*). HECS measures, learns, plans and
scores every day, and never takes control. The plan score is kept apart for days HECS ran the
battery and days something else did, so you can compare them fairly. On Sigenergy, remote EMS for
Home Assistant and SmartShift cannot both be on. If your own automations run a car or a load, see
[A home that keeps its own automations](loads.md#a-home-that-keeps-its-own-automations).

**Does it work with Amber's 5-minute prices?**
Yes. See [Amber Electric](power-plans.md#amber-electric). Turn on **Plan in the steps of my
price** if the battery plan should follow each price instead of the average of the half hour.

**Which plan would be cheapest for my house?**
Open the **Cheapest power plan** sensor. It prices your real last 30 days on each plan, and with a
battery it also shows what each plan could cost with the battery timed for it. It needs one full
day of recorded use first, and it is an estimate, not a promise of your next bill. See
[power plans](power-plans.md#would-another-plan-be-cheaper).

**Can two houses use it?**
One Home Assistant, one house.

**Will it work with a virtual power plant?**
Not for control. Your power company already controls the battery then.

**Can it handle demand charges?**
Yes. It tracks the highest half hour of the month, uses the battery to keep it down, and pauses
cars and flexible loads near a new high. The planner can only choose inverter modes, so the
battery covers whole half hours or none. See [demand charges](power-plans.md#demand-charges).

**Can it handle prices that change after so many kWh?**
Yes, for a daily limit on a buying period, such as free power up to a set number of kWh a day.
Limits by the month or quarter, and limits on selling, are not covered. See
[daily limits](power-plans.md#daily-limits-on-free-or-cheap-power).

**Can it find my plan for me?**
In Australia, yes, except in the NT. **Find my plan** reads the plans that retailers publish
for everyone. Your postcode stays in Home Assistant. In WA, on Perth time, it shows the three
Synergy plans instead, and HECS compares them by itself. In the NT, type the prices from your
bill. In parts of regional WA another company sells the power, so type the prices from your bill
there too. See [power plans](power-plans.md#find-your-plan-australia).

**Can it start my dishwasher?**
It can tell you the best time, and an [automation](automations.md#examples) can do the rest.

## Contributing

**Can I help?**
Please do. The most useful thing is to tell us how it went with your inverter or charger, good or
bad. [CONTRIBUTING.md](../CONTRIBUTING.md) explains how.
