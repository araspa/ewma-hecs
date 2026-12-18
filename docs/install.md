# Install

## Before you start

You need:

- **Home Assistant 2026.10 or newer.** Check under **Settings > About**.
- **Power sensors.** At the very least, one that shows how much power comes from the grid. If
  you have solar or a battery, you need their sensors too. No sensors yet? HECS can
  [connect to many inverters itself](connect.md).

It helps a lot to set up Home Assistant's own **Energy dashboard** first, including the power
sensors. The HECS wizard reads it and fills in most of your meters.

If you want HECS to control your battery, look at [Connect your inverter directly](connect.md)
first. If yours is not there, install the integration for your inverter and make sure you can
control the battery by hand with it. [Inverters](inverters.md) says which one to use.

## With HACS

[HACS](https://hacs.xyz) is the usual way to add community integrations.

1. Press this button:

   [![Open this repository in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=araspa&repository=ewma-hecs&category=integration)

   If the button does not work: open HACS, open the three-dot menu at the top right, choose
   **Custom repositories**, paste `https://github.com/araspa/ewma-hecs`, choose the type
   **Integration** and press **Add**. Then search for **EWMA + HECS**.
2. Press **Download**.
3. Restart Home Assistant.

## By hand

1. Download this repository as a zip file and open it.
2. Copy the folder `custom_components/hecs` into the `custom_components` folder that sits
   beside your `configuration.yaml`. Make that folder if it is not there. You should end up
   with `custom_components/hecs/manifest.json`.
3. Restart Home Assistant.

## Add the integration

[![Add the integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hecs)

Or go to **Settings > Devices & services > Add integration** and search for **EWMA + HECS**.

The [set-up guide](wizard.md) goes through every question. Allow about fifteen minutes, and
have a recent power bill with you.

You can add HECS once per Home Assistant. One house, one plan.

## What happens first

- HECS reads your meters every 30 seconds and makes a new plan every five minutes.
- If the recorder has history for your meters, HECS learns from up to 60 past days.
- **It starts in learning mode.** It controls nothing until you turn on the **Control** switch.
  The **Mode** sensor says when it is ready. Read [safety](safety.md) first.

## Change your answers

Open **Settings > Devices & services > EWMA + HECS** and press **Configure**. Pick the part
you want to change. HECS restarts itself with the new answers and keeps what it has learned.

Cars, pool pumps, hot water, air conditioning, appliances and comparison plans are added with
the buttons on the same page.

## Update

With HACS: press **Update** when it offers one, then restart Home Assistant.
By hand: replace the `hecs` folder with the new one and restart.

Your settings and everything HECS learned are kept.

## Remove

1. Go to **Settings > Devices & services > EWMA + HECS**.
2. Open the three-dot menu and choose **Delete**. If HECS was controlling the battery, it
   hands it back to the inverter first.
3. Look at your inverter's own app and make sure the battery is in its normal mode.
4. Remove the download in HACS, or delete the `custom_components/hecs` folder, and restart.
