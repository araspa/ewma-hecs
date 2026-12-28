# Install

## Before you start

You need:

- **Home Assistant 2026.10 or newer.** Check under **Settings > About**.
- **Power sensors.** At the least, one that shows how much power comes from the grid. With solar
  or a battery you need their sensors too. If you have no sensors yet, HECS can
  [connect to many inverters itself](connect.md).

Set up Home Assistant's own **Energy dashboard** first if you can, including the power sensors.
The HECS wizard reads it and fills in most of your meters.

If you want HECS to control your battery, read [Connect your inverter directly](connect.md) first.
If yours is not there, install the integration for your inverter and make sure you can control the
battery by hand with it. [Inverters](inverters.md) says which one to use.

## From the Marketplace or HACS

Home Assistant 2026.11 and newer has the **Marketplace** built in, under **Settings**. It took
over from [HACS](https://hacs.xyz). On Home Assistant 2026.10 you use HACS. The button below opens
the right one. HECS is installed by repository link, so you do not need to find it in a catalogue
search.

1. Press this button:

   [![Open this repository in the Marketplace or HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=araspa&repository=ewma-hecs&category=integration)

2. Add and install it:

   - **Marketplace (2026.11 and newer).** If the button does not work: open
     **Settings > Marketplace**, choose **Add from link** and paste
     `https://github.com/araspa/ewma-hecs`. The Marketplace asks you to connect GitHub the first
     time you add a link. You approve that on GitHub; it reads public information only. Then
     press **Install**. Home Assistant takes you straight to the set-up. If it asks for a
     restart instead, restart first.
   - **HACS (2026.10).** If the button does not work: open HACS, open the three-dot menu at
     the top right, choose **Custom repositories**, paste
     `https://github.com/araspa/ewma-hecs`, choose the type **Integration** and press **Add**.
     Then search for **EWMA + HECS**, press **Download** and restart Home Assistant.

HACS cannot be installed on Home Assistant 2026.11 or newer. If you had it, Home Assistant
moved what you installed to the Marketplace by itself.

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

You can add HECS once per Home Assistant: one house, one plan.

## What happens first

- HECS reads your meters every 30 seconds and makes a new plan every five minutes.
- If the recorder has history for your meters, HECS learns from up to 60 past days.
- It starts in learning mode and controls nothing until you turn on the **Control** switch. The
  **Mode** sensor says when it is ready. Read [safety](safety.md) first.

## Change your answers

Open **Settings > Devices & services > EWMA + HECS**, press **Configure** and pick the part you
want to change. HECS restarts itself with the new answers and keeps what it has learned.

Cars, pool pumps, hot water, air conditioning, appliances and comparison plans are added with
the buttons on the same page.

## Update

From the Marketplace or HACS: Home Assistant shows the update under **Settings**. Press
**Update**, then restart Home Assistant. By hand: replace the `hecs` folder with the new one and
restart. Then reload any open HECS page.

Your settings and everything HECS learned are kept.

You can update in the middle of a **Watch only** comparison. The days already compared stay.
The daily test run needs a whole day from midnight, so the day you restart is left out of it
and counting goes on the next day. The five-minute comparison skips only the minutes around
the restart.

## Remove

1. Go to **Settings > Devices & services > EWMA + HECS**.
2. Open the three-dot menu and choose **Delete**. If HECS was controlling the battery, it
   hands it back to the inverter first.
3. Look at your inverter's own app and make sure the battery is in its normal mode.
4. Uninstall it in the Marketplace or HACS, or delete the `custom_components/hecs` folder,
   and restart.
5. HECS does not remove its dashboard. If it added a tab to your Overview, delete the **HECS**
   tab. If it made a **HECS** dashboard, delete it under **Settings > Dashboards**.
