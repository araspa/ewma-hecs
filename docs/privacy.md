# Privacy

HECS runs on your own Home Assistant. There is no HECS account, no HECS server and no tracking.

## What stays at home

| What | Where | How long |
| --- | --- | --- |
| Your answers from the set-up guide | Home Assistant's own settings | Until you remove HECS |
| The address of your inverter, and its password if it needs one. Only if you [connect it directly](connect.md). | Home Assistant's own settings | Until you forget the connection or remove HECS |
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

**The weather and solar forecast.** HECS asks [Open-Meteo](https://open-meteo.com) for the weather.
The request has your latitude and longitude, rounded to two decimals (about a kilometre), and the
tilt and direction of your panels. It has no name, account or key. Like any website, Open-Meteo can
see your internet address. You can turn this off in the settings if you have another solar
forecast.

**The AI, only if you set it up.** HECS talks only to the AI Task entity that *you* chose. If
that AI runs in the cloud, its maker sees what is sent. If it runs at home, nobody does. This is
everything that can be sent:

| When | What is in it |
| --- | --- |
| Each evening, for the second opinion | The solar and house energy for each of the last seven days, with the weekday and the warmest hour. Tomorrow's temperature range and sunlight. What HECS itself expects. |
| Each night, for the note on yesterday | The finished day, hour by hour: solar energy, energy used by the house and the cars, energy bought and sold, the battery level and the price. What the day cost, the least it could have cost, and how far the forecasts were off. |
| Each evening, **only if you picked a calendar** | The names and times of tomorrow's events from that one calendar. Event names can say a lot: pick a calendar you are happy to share, or leave the field empty. |
| When you paste a bill | Only the lines that talk about prices and times. A filter then throws away lines that look personal: an account, a payment, a web address, a street, a postcode, a phone number, or any number of eight digits or more. It works on words and patterns, so it cannot know a name: a name that sits on a price line can get through. At most 60 lines go out. Read what you paste, and delete what you do not want to send. |

Apart from the calendar, there are no names, addresses or entity names in any of it. The AI's
guess can move tomorrow's forecast only if you turned that on, and it never controls the battery.

**Questions by voice, only if you use them.** When you ask Assist about your energy, the answer
goes to the assistant that you set up in Home Assistant. It has the battery level, prices, the
plan, the names you gave the house, your cars and your loads, and the messages from the Health
sensor. If that assistant is a cloud service, it sees the answer.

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

**The anonymous report** is the easiest thing to share. The action `hecs.get_report` gives a short
report: what kind of house it is, how well HECS forecasts there and how close the plan came to the
best possible. It has no names, entities, addresses, places, prices or money, and the battery size
is given as a range. It is not sent anywhere. You copy it yourself.

**Download diagnostics** gives you a file that is meant to be safe to share:

- Entity names are replaced with numbers.
- The names you typed, your notify service, your own inverter actions, the plan name and your
  coordinates are taken out.
- Where a car or person is, is hidden.
- Everything about a direct connection that could identify you is taken out: address, serial
  number, user name and password.

It does have your meter readings, prices, battery size, the plan and what HECS learned about your
house.

**Read it before you post it.** The names you typed are also taken out of the lines under `problems`
and `why`, but no program catches everything. Logs and screenshots are not cleaned at all. Cover addresses,
number plates, account numbers and the names of people.

## About this project

HECS grew out of one real house. Nothing from that house is in this project: no names, addresses,
meter data or passwords. The numbers in the screenshots are made up.
