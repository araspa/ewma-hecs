# Security

## Report a problem privately

Please use
[a private report](https://github.com/araspa/ewma-hecs/security/advisories/new),
not a public issue. Say what can go wrong and how to make it happen. Never include your
own tokens, passwords or address.

Only the newest release gets fixes.

## If you posted something private by mistake

Change the password or delete the token first. Editing an issue is not enough, because
the old text stays in its history. Then report it privately so the issue can be deleted.

## What this software can touch

- It runs inside your Home Assistant and can use the entities you choose in the setup.
- If you connect your inverter directly, it keeps the inverter's address, and the user name
  and password if it needs them, in Home Assistant's own settings. It sends them to nothing
  but that inverter. Most inverters have no password on this connection, so anyone on your
  home network can use it. Never open port 502, 1502 or 6607 to the
  internet.
- With the built-in forecast on, it sends your location, rounded to about a kilometre, to
  [Open-Meteo](https://open-meteo.com) for the weather. You can turn that off.
- It sends nothing to the authors. There is no tracking.
- If you choose an AI Task for a second opinion, it receives your energy totals and forecasts. It
  also receives each finished day hour by hour if you turn reviews on, tomorrow's event names and
  times if you pick a calendar, and the price lines of a bill if you paste one. Its forecast can
  move the HECS forecast only if you turn that on, by at most a fifth. It never controls anything
  itself. [Privacy](docs/privacy.md) lists all that is sent.
- If you pick **Find my plan** (Australia), it reads plan lists from the public Consumer Data Right
  servers. Your postcode is not sent.

A battery that charges or stops at the wrong time costs money and can leave you without
backup. It is a safety matter when a limit you set, such as the main breaker limit, is
ignored. Please report that here too.
