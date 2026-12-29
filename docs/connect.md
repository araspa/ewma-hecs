# Connect your inverter directly

HECS can talk to many inverters and batteries itself, over your home network. You do not need
another integration, an account or a cloud service for that. In the wizard, choose **Look for
inverters on my network**, tick yours, and go on.

If your inverter already works in Home Assistant, you can skip this and use its sensors. Both
ways are fine. Do not use both to *control* the battery at the same time.

> **Tested status.** The drivers were written from the makers' documents and from the source
> code of well-known open projects, and tested against pretend inverters. They still need
> reports from real ones. Leave **Control** off for a few days, compare the readings with
> the maker's app, and follow [Test it safely](inverters.md#test-it-safely). Then please
> [report how it went](https://github.com/araspa/ewma-hecs/issues/new/choose), also when it
> simply works. [What has been tested](inverters.md#what-has-been-tested-on-real-equipment) lists
> every connection.

- [What it can do for each make](#what-it-can-do-for-each-make)
- [SolaX, step by step](#solax-step-by-step)
- [iStore and Huawei, step by step](#istore-and-huawei-step-by-step)
- [Other makes](#other-makes)
- [If it is not found](#if-it-is-not-found)
- [How the search works](#how-the-search-works)

## What it can do for each make

| Make | Reads | Controls | If Home Assistant stops during an order |
| --- | --- | --- | --- |
| **SolaX** X1 and X3, generation 4 and later | Yes | Charge, hold, sell | The order runs out by itself within 20 minutes |
| **SolaX** generation 3 | Yes | No | |
| **iStore** and **Huawei** SUN2000 with a battery | Yes | Charge, hold, sell. Needs the installer login, or the network dongle. | Charging and selling run out within 20 minutes. Hold stays. |
| **Fronius** GEN24 with a battery | Yes | Charge, hold, sell. Hold and charge are [tested on a real one](inverters.md#fronius-gen24-the-first-real-test). | Runs out by itself if the inverter supports that. The wizard says which. |
| **Sungrow** SH | Yes | Charge, hold, sell | Stays |
| **Sigenergy** | Yes | Charge, hold, sell | Stays |
| **Victron** with a GX device | Yes | Charge, hold, sell | See [Other makes](#other-makes) |
| **GoodWe** ET, EH, BT, BH | Yes | Charge, hold | Stays |
| **SolarEdge**, **SMA** and others that follow SunSpec | Yes | No. Use a [preset](inverters.md#pick-a-preset) for SolarEdge. | |

*Stays* means that the inverter keeps the last order until Home Assistant is back, or until you
choose the normal mode in the maker's own app.

Not in the list? Choose **Continue** and use the sensors of any integration that works with your
inverter. [Inverters and batteries](inverters.md) has presets for more makes.

Several batteries: some inverters do not say how big their battery is. Then HECS does not fill
in the size. Type the size of all your batteries together in the battery settings. If HECS
cannot work out the total level without it, the level reads unknown, HECS does not control the
battery, and **Health** asks for the size.

An inverter saved under two addresses is counted once. After a lost connection HECS checks that
it has reached the same inverter.

## SolaX, step by step

**What you need**

- An X1 or X3 hybrid, or an AC battery inverter. Generation 4 and later can be controlled.
  Generation 3 can only be read.
- A way onto your network that speaks Modbus. Look at the dongle on the bottom of the inverter:

| What is plugged in | Works? |
| --- | --- |
| **Pocket WiFi 3.0**, or a newer dongle | Yes, with firmware V3.005.01 or later (the 3.0 type "SS" needs V3.031.02) |
| Pocket WiFi 2.0 or Plus, Pocket WiFi+LAN, Pocket WiFi+4G | SolaX lists these as able to speak Modbus TCP with their latest firmware (V3.005.01, V1.001.20, V1.001.23). Not tried here, so please report how it goes. |
| Pocket WiFi 1.0, or a dongle that stays on old firmware | No. Update it in the SolaXCloud app, change it for a newer one, or use an adapter. |
| An RS485-to-network adapter on the inverter's COM port | Yes. Set it to Modbus TCP, port 502. |

**Steps**

1. In the SolaXCloud app, check that the dongle is online and update its firmware if the app
   offers it.
2. In your router, find the dongle and give it a **fixed address** (often called a DHCP
   reservation). SolaX dongles may restart at night and can come back with another address.
3. In HECS choose **Look for inverters on my network**. If it is not found, choose **Type an
   address**, pick **SolaX** and type the address. Leave port and unit empty.
4. You should see something like *SolaX X1 hybrid (generation 4)*. Tick it.
5. On **Do these numbers look right?**, compare with the SolaXCloud app.
6. On **Who controls the battery?**, choose the direct connection. Nothing happens until you
   turn on **Control** later.

**Good to know**

- There is no user name or password for this. A few inverters are locked by the installer. If an
  order is refused, HECS says so. Then forget the connection, choose **Type an address**, and
  enter the installer's code for the advanced settings as the password.
- HECS uses the *remote control* registers. They are in the inverter's working memory, so using
  them often does not wear anything out. Each order has its own end time. To check this on
  yours, while HECS charges the battery from the grid, take the Home Assistant computer off the
  network, and check that the inverter is back to normal after 20 minutes. Stopping Home Assistant
  does not test this, because HECS gives the battery back first. If the inverter still charges, set
  it to **Self use** in the SolaXCloud app. Please report what you see.
- A model that is newer than the ones HECS knows is read but not controlled. The wizard then
  shows the first letters of its serial number. Report those and the model name, never the whole
  number.
- Leave the inverter's own work mode on **Self use**. That is what it goes back to.
- Do not run the SolaX Modbus integration with its own automations for the battery at the same
  time.

## iStore and Huawei, step by step

iStore inverters and batteries are made by Huawei and answer in the same way, so this guide is
for both.

**What you need**

- The **installer login** of the inverter. The user name is usually `installer`. The password was
  set by the person who installed the system. It is **not** the login of the iStore, Univers or
  FusionSolar app. Ask your installer for it: it is your system. HECS never guesses passwords.
- The inverter or its dongle on the same home network as Home Assistant.

There are two ways in. HECS tries both.

| Way | Port | Login |
| --- | --- | --- |
| The network dongle (SDongle) | 502 | No login, but your installer has to allow Modbus TCP in it |
| The inverter itself | 6607 | The installer login |

**Steps**

1. Ask your installer for the password, or ask them to allow the local connection for you.
2. In the app, connect to the inverter itself (not through the cloud), log in as installer and
   look for **Communication configuration**. Allow the local connection there. It is called
   *Local O&M* in some versions, and *Modbus TCP* for the dongle. Menus differ between versions.
3. While you are there, check that **Charge from grid** is on. Otherwise the battery only fills
   from the sun, whatever HECS asks.
4. **Close the app.** These inverters accept only one or two programs at a time.
5. In your router, give the inverter or dongle a fixed address.
6. In HECS choose **Look for inverters on my network**. Tick yours and type the installer
   login. If you do not have the login yet, choose **Skip this one** and come back later with
   **Configure**.
7. On **Do these numbers look right?**, compare with the app.

**Good to know**

- Buying and selling can only be read if a power meter is connected to the inverter. The wizard
  tells you when none answers. You can then pick another grid sensor.
- Charging and selling end by themselves. For *hold*, HECS sets the most the battery may discharge to
  zero and puts your old value back afterwards. If Home Assistant breaks down during a hold, look
  at **Maximum discharge power** in the app.
- HECS tries the slave id 1 first (the dongle) and then 0 (often the inverter's own network).
- If you use the Huawei Solar integration as well, the inverter may refuse one of the two. Use one.
- Without the installer login HECS cannot control the battery directly. You can still take the
  readings from a Home Assistant integration for the maker's online account, and let HECS advise.

## Other makes

| Make | What to switch on |
| --- | --- |
| **Fronius** GEN24 | The inverter's own web page: **Communication > Modbus**. Choose TCP as server and allow inverter control. |
| **Sungrow** | Connect the network port of the inverter or a WiNet dongle with recent firmware. Modbus is usually on. |
| **Sigenergy** | Your installer switches on the Modbus TCP server in the mySigen app. |
| **Victron** | On the GX device: **Settings > Services** (or **Integrations**) **> Modbus TCP**. |
| **GoodWe** | A network kit that speaks Modbus TCP, switched on in the SolarGo app. |
| **SolarEdge** | Your installer switches on Modbus TCP in the SetApp app. |
| **SMA** | The inverter's web page: switch on the Modbus TCP server. |

Victron steers what the grid meter should show, not the battery itself. HECS works out that
number from what the house and the sun do at the moment, and gives the order again regularly.
If Home Assistant stops in the middle of a hold, the GX device keeps that hold. HECS clears it
when it is back. To clear it yourself, switch off **Limit inverter power** on the ESS page of the
GX device.

If HECS has to allow a Fronius to charge from the grid for an order, it takes that permission
back afterwards.

## If it is not found

Work down this list from the top.

1. **Modbus is off.** It is off by default on many inverters. See the steps for your make above.
2. **Something else is connected.** Close the maker's app. Switch off other integrations that use
   the same inverter, at least for the test.
3. **Another network.** The inverter must be on the same network as Home Assistant, not on a guest
   network or a separate one for smart devices. If yours is separate on purpose, allow Home
   Assistant to reach the inverter's address and use **Type an address**. The search does not
   look in other networks.
4. **An unusual port or unit.** If you use an adapter, look at its settings and enter them with
   **Type an address**.
5. **The dongle.** Cloud-only dongles do not answer at home. Look for a newer model, a network
   port on the inverter, or an RS485 adapter.

Still nothing? Open an [inverter report](https://github.com/araspa/ewma-hecs/issues/new/choose)
with the make, the model and the dongle. Leave out serial numbers and addresses.

## How the search works

- It only runs when you press the button.
- It looks at the home network Home Assistant is on, at most 254 addresses for each network
  card. It never leaves your house.
- It tries the few ports inverters use, and asks whatever answers what it is. It only reads.
- It does not try any password you did not type.

A password you type is saved in Home Assistant with the rest of its settings, like the passwords
of your other integrations. It is sent to the inverter only. With iStore and Huawei, the password
itself is never sent: both sides prove that they know it. It is left out of the
diagnostics file.

## Energy dashboard

With a direct connection, HECS also makes the sensors that Home Assistant's Energy dashboard
needs: solar, grid in and out, battery in and out, in kWh. Go to **Settings > Dashboards >
Energy** and pick them. They start at zero on the day you install HECS.
