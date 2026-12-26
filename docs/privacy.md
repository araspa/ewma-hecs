# Privacy

HECS runs on your own Home Assistant. There is no HECS account, no HECS server and no tracking.

## What stays at home

| What | Where | How long |
| --- | --- | --- |
| Your answers from the set-up guide | Home Assistant's own settings | Until you remove HECS |
| The address of your inverter, and its password if it needs one. Only if you [connect it directly](connect.md). | Home Assistant's own settings | Until you forget the connection or remove HECS |
| Phase monitoring, when enabled. Up to five line observations per car, rate averages by charge level and the sensor references they belong to | Home Assistant’s local storage | Until monitoring is cleared and saved, the sources change or HECS is removed |
| What it learned | Home Assistant's `.storage` folder | Until you remove HECS |
| Energy, price and temperature for each hour | Home Assistant's `.storage` folder | 400 days |

All of it is included in Home Assistant's own backups. Remove the integration and HECS deletes what
it learned and the history.

A power history says a lot about people: when they wake up, when they are away. Treat your backups
like a diary.

A direct connection talks to the inverter over your home network the way the inverter expects,
which for Modbus means without encryption. The access code for a SolaX inverter crosses the network
as it is; a Huawei password does not (only a check value of it does). That is fine on your own
network. Do not open the inverter's port to the internet, and keep guests on a separate Wi-Fi.

## What leaves your house

**The weather and solar forecast.** If you turn on **Use the built-in forecast**, HECS asks
[Open-Meteo](https://open-meteo.com) for the weather. The request has your latitude and longitude,
rounded to two decimals (about a kilometre), and, with solar, the tilt and direction of your panels.
It has no name, account or key. Like any website, Open-Meteo can see your internet address. With
solar, you can turn this off under **Panels and solar forecast** if you have another solar forecast.
Without solar, the switch is under **Your house and Watch only**, and nothing is sent until you turn
it on.

**AI requests are optional.** Watch only prevents HECS from controlling devices. It does not prevent requests you enabled. Forecasts, hourly reviews and calendar access have separate choices. Scheduled requests share a monthly allowance. [Check the limits and data choices](ai-comparison.md).

HECS talks only to the AI Task entity that *you* chose. If
that AI runs in the cloud, its maker sees what is sent. If it runs at home, nobody does. This is
everything that can be sent:

| When | What is in it |
| --- | --- |
| Each evening, for the second opinion | The solar and house energy for each of the last seven days, with the weekday and the warmest hour, and "at least" before the solar energy when the panels were held back. Tomorrow's temperature range and sunlight. What HECS itself expects. |
| Each night, **only if you enable reviews** | The finished day, hour by hour: solar energy, energy used by the house, the cars and the loads HECS can switch, energy bought and sold, the battery level and the price. What the day cost, the least it could have cost, what it would have cost with no planning, how much of the gap came from running short and how much from buying or keeping too much, and how far the forecasts were off. |
| Each evening, **only if you picked a calendar** | The names and times of tomorrow's events from that one calendar. Event names can say a lot: pick a calendar you are happy to share, or leave the field empty. |
| When you choose the connection test | A fixed, fictional question. The provider may charge for it. |
| When you paste a bill | Only the lines that talk about prices and times. A filter then throws away lines that look personal: an account, a payment, a web address, a street, a postcode with its state, a phone number, a date of birth, a pension, a concession or a medical need, or any number of eight digits or more. It works on words and patterns, so it cannot know a name, a postcode on its own, or an address with no street word such as a unit and building name. Any of these can get through if it sits on a price line. At most 60 lines go out. Read what you paste, and delete what you do not want to send. |

Apart from the calendar and a pasted bill, there are no names, addresses or entity names in any of it. The AI's
guess can move tomorrow's forecast only if you turned that on, and it never controls the battery.

**Questions by voice, only if you use them.** When you ask Assist about your energy, the answer
goes to the assistant that you set up in Home Assistant. It has the battery level, prices, the
plan, the names you gave the house, your cars and your loads, and the messages from the Health
sensor. When you ask how yesterday went, it also has what the day cost and could have cost, and the
note and tip that the review AI wrote, if there are any. For each car it has whether it is at home
and plugged in, how full it is, the level to charge to, when it must be ready and what HECS is
doing with it. If that assistant is a cloud service, it sees the answer, and can tell from it when
a car is away.

**Messages, only if you set them up.** They go through the notify service that you chose. Phone
messages pass through the servers that Home Assistant's app uses, and a message can say things
like *the car is not plugged in*. With nobody chosen, they stay in Home Assistant's own
notifications.

**Find my plan, only if you pick it (Australia).** HECS reads the plans that retailers must
publish under the Consumer Data Right. The list of retailers comes from the Consumer Data Right
register (`api.cdr.gov.au`). The plans come from the address the register gives for your
retailer, which for most retailers is the Australian Energy Regulator's server
(`cdr.energymadeeasy.gov.au`). Only `https` addresses are used. It asks for three things: the
list of retailers, your retailer's list of plans (a long list comes in pages), and the one plan
you picked. **Your
postcode is never sent.** HECS downloads the retailer's whole list and looks for your postcode on
your own computer. The requests carry no name, account or key, only a plain program name. Like
any website, those servers can see your internet address. Nothing is fetched until you pick
**Find my plan**.

**Storm watch fetches nothing.** It reads the warning and weather entities you already have in
Home Assistant.

**The search for inverters does not leave your house.** It runs only when you press the button, and
looks only at the home network that Home Assistant is on. It reads, changes nothing, and tries no
password that you did not type.

**Everything else goes through integrations that you already have**, such as your car, your
inverter or your power company. Their own privacy rules apply.

**No telemetry.** HECS never reports how it is used, what you have or how it went. There is no
crash reporting and no usage count. The only way anything about your house reaches the project is
a report that you copy and post yourself.

## Posting a bug report

**Keep reports and diagnostic files local.** The action `hecs.get_report` returns
a summary with equipment types, counts, battery size ranges and performance
metrics. These details can identify an installation even without a name.
Use synthetic examples when reporting a problem.

The [HECS support report](troubleshooting.md#report-a-problem) is generated on demand for administrators. It includes power, charging activity, battery settings, prices and a day of hourly readings. If phase monitoring is enabled it includes a numerical snapshot of grid currents, voltage, signed power, meter status, line assignments and charging estimates. The HECS log holds only bounded warning locations and decision samples in memory. Reloading the entry clears that log. The report omits entity IDs, names, locations, keys, raw messages, calendar events and AI text. It also holds the hours ahead: expected use, sun, prices and battery level, with what each car and load still needs, so that the plan can be run again elsewhere. The dates in that part are made up and the clock times are real. It can still reveal household routines. Review it before any private sharing.

Home Assistant's separate **Download diagnostics** applies some redactions.

- Entity names are replaced with numbers.
- Of what your entities show, only numbers and plain words such as on or off are kept.
- The names you typed, your notify service, your own inverter actions, the plan name and your
  coordinates are taken out.
- Where a car or person is, is hidden.
- Everything about a direct connection that could identify you is taken out: address, serial
  number, user name and password.

It does have your meter readings, prices, battery size, the plan and what HECS learned about your
house. It also holds the hours ahead: expected use, sun, prices and battery level.

Logs and screenshots are not automatically redacted. Avoid uploading them.

## Documentation and examples

Use simulated data for public examples and screenshots. Keep bills, diagnostics,
equipment identifiers and installation details out of issues and pull requests.
