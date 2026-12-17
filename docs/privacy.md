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

## What leaves your house

**The weather and solar forecast.** HECS asks [Open-Meteo](https://open-meteo.com) for the weather.
The request has your latitude and longitude, rounded to two decimals (about a kilometre), and the
tilt and direction of your panels. It has no name, account or key. Like any website, Open-Meteo can
see your internet address. You can turn this off in the settings if you have another solar
forecast.

**The second opinion, only if you set it up.** Once in the evening HECS sends a short question to
the AI Task entity that *you* chose. It has:

- the solar and house energy for each of the last seven days, with the weekday and the warmest hour
- tomorrow's temperature range and sunlight
- what HECS itself expects

There are no names, addresses or entity names in it. If your AI runs in the cloud, its maker sees
those numbers. If it runs at home, nobody does. The AI can only give an opinion. HECS scores it and
never follows it.

**Messages, only if you set them up.** They go through the notify service that you chose. Phone
messages pass through the servers that Home Assistant's app uses, and a message can say things
like *the car is not plugged in*.

**The search for inverters does not leave your house.** It runs only when you press the button, and
looks only at the home network that Home Assistant is on. It reads, changes nothing, and tries no
password that you did not type.

**Everything else goes through integrations that you already have**, such as your car, your
inverter or your power company. Their own privacy rules apply.

## Posting a bug report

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
