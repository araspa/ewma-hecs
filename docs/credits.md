# Credits

HECS was written from scratch, and no code was copied from the projects below. The ideas stand on
the shoulders of many people who shared their work. If you want to learn about home energy, read
theirs too.

## Battery and energy planning

| Project | What we learned | Licence |
| --- | --- | --- |
| [Predbat](https://github.com/springfall2008/batpred) | The reference for planning a battery against prices, and how many inverters there are | Its own terms |
| [EMHASS](https://github.com/davidusb-geek/emhass) | Optimising the whole house at once | MIT |
| [HAEO](https://github.com/hass-energy/haeo) | Energy optimisation as a native integration | MIT |
| [Energy-pilot](https://github.com/Clahen86/Energy-pilot) | Presenting a plan that people can read. Testing the control before trusting it, stepping aside when something else steers the battery, a trial day, and stopping selling when the price is below zero | MIT |
| HomeEnergyOS, Helios-Forecast, sem-community, ha-smart-battery-pilot | Other views of the same problem | See each project |
| [PowerSync](https://github.com/Bolagnaise/PowerSync) | What Australian households on live prices ask for: curtailment, VPPs, demand windows | See the project |
| [OEC Tariff AU](https://github.com/Open-Energy-Collective/ha-tariff-au) | Australian network tariffs and demand windows in Home Assistant | See the project |
| [Amber Express](https://github.com/hass-energy/amber-express) | Amber's demand window and price spikes, and that a demand window nobody reports is unknown, not off | MIT |
| [evcc](https://github.com/evcc-io/evcc) | Weekday car plans and charging late to spare the car's battery | MIT |
| [EOS](https://github.com/Akkudoktor-EOS/EOS), [bess-manager](https://github.com/johanzander/bess-manager), [heatpump_optimizer](https://github.com/tvofi/heatpump_optimizer) | What a stored kWh is worth, demand charges counted in clock blocks, and a solar caution that corrects itself | See each project |
| [pv_opt](https://github.com/stevebuk1/pv_opt), [GivTCP](https://github.com/britkat1980/giv_tcp) | How a battery slows as it fills | See each project |
| [OpenEMS](https://github.com/OpenEMS/openems), [FlexMeasures](https://github.com/FlexMeasures/flexmeasures), [REopt](https://github.com/NatLabRockies/REopt.jl), [BLAST-Lite](https://github.com/NatLabRockies/BLAST-Lite), [OCHRE](https://github.com/NatLabRockies/OCHRE) | How research and commercial energy managers treat peaks, limits on selling and battery wear | See each project |
| [ha-power-bill-au](https://github.com/cloudbr34k84/ha-power-bill-au) | Australian bills, and estimating a demand charge | See the project |
| [gridiq](https://github.com/CTRDevelopments/gridiq) | Asking for the battery test again when the inverter set-up changes after it passed | Apache-2.0 |

## Cars

| Project | What we learned | Licence |
| --- | --- | --- |
| [evcc](https://github.com/evcc-io/evcc) | Solar charging that is gentle on the car, and simple modes | MIT |
| [EV Smart Charging](https://github.com/jonasbkarlsson/ev_smart_charging) | Ready-by charging at the lowest price | MIT |
| [TeslaBleHttpProxy](https://github.com/wimaha/TeslaBleHttpProxy) | Talking to a car at home, without the cloud | Apache-2.0 |
| [TeslaSolarCharger](https://github.com/pkuehnel/TeslaSolarCharger), [openWB](https://github.com/openWB/core), V2G Liberty | Starting on part sun, a gap before a refill, and splitting a charge into sun, battery and grid | See each project |

## Loads, heating and cooling

| Project | What we learned | Licence |
| --- | --- | --- |
| [Solar Optimizer](https://github.com/jmcollin78/solar_optimizer) | Sharing spare sun between devices | MIT |
| [ha-preheat](https://github.com/Ecronika/ha-preheat) | Learning how fast a room warms up | MIT |
| [Smart-Heating-Control](https://github.com/sandreialexandru/Smart-Heating-Control) | Respecting people who press the button themselves | MIT |
| [Versatile Thermostat](https://github.com/jmcollin78/versatile_thermostat) | A thermostat that learns, and what to show while it does | MIT |
| [Pool Pump Manager](https://github.com/oncleben31/ha-pool_pump) | Pool pump hours that follow the water temperature | MIT |
| [Powercalc](https://github.com/bramstroker/homeassistant-powercalc) | Throwing out readings that cannot be true, and the cost of what is always on | MIT |

## Forecasts

| Project | What we learned | Licence |
| --- | --- | --- |
| [Solcast PV Forecast](https://github.com/BJReplay/ha-solcast-solar) | A careful forecast with a daily allowance | Apache-2.0 |
| [Open-Meteo Solar Forecast](https://github.com/rany2/ha-open-meteo-solar-forecast) | Turning free weather data into solar power | Apache-2.0 |
| [roofcast](https://github.com/JustAnotherPU/roofcast) | A solar forecast that checks itself against what the roof really made | See the project |

## Inverters

| Project | What we learned | Licence |
| --- | --- | --- |
| [Sungrow SHx Modbus](https://github.com/mkaiser/Sungrow-SHx-Inverter-Modbus-Home-Assistant) | How Sungrow hybrids take orders | MIT |
| [Huawei Solar](https://github.com/wlcrs/huawei_solar) | Its actions for forced charging | AGPL-3.0 |
| [Fronius Modbus](https://github.com/callifo/fronius_modbus) | Storage control on Fronius | Apache-2.0 |
| [evcc templates](https://github.com/evcc-io/evcc) | Which values to read and write on many makes of inverter | MIT |
| [SolaX Modbus](https://github.com/wills106/homeassistant-solax-modbus) | The remote control of SolaX, and telling the generations apart | Apache-2.0 |
| [huawei-solar-lib](https://github.com/wlcrs/huawei-solar-lib) | How the login of Huawei and iStore inverters works. Facts only, because its licence differs from ours. | AGPL-3.0 |
| [Sigenergy Local Modbus](https://github.com/TypQxQ/Sigenergy-Local-Modbus) | Remote control of Sigenergy | MIT |
| [goodwe](https://github.com/marcelblijleven/goodwe) | The registers of GoodWe hybrids | MIT |
| [dbus_modbustcp](https://github.com/victronenergy/dbus_modbustcp) | Victron's own list of registers | See project |

HECS does not contain these integrations. With a preset it uses the entities and actions they
give you, so you install them yourself and their own licences apply. The direct connections were
written new, from the facts in public projects and pages and in the makers' documents. Each
inverter file in `custom_components/hecs/link` names its sources.

## Dashboards

[Power Flow Card Plus](https://github.com/flixlix/power-flow-card-plus) goes well beside the HECS
dashboard. [Energy Wizard](https://github.com/murre87/energywizard) (AGPL-3.0) showed how friendly
energy can look.

## Data

Weather data by [Open-Meteo.com](https://open-meteo.com), under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The free service is for non-commercial
use.

Australian plans in **Find my plan** come from the Consumer Data Right product reference data:
the plans that energy retailers must publish, collected by the
[Australian Energy Regulator](https://www.aer.gov.au). HECS reads the public API, with no account
and no key. How to read it was learned from the published
[Consumer Data Standards](https://consumerdatastandardsaustralia.github.io/standards/). Ideas
only: no code was copied.

## Methods

- **EWMA**, the exponentially weighted moving average, was described by S. W. Roberts in 1959 for
  spotting small changes in a factory.
- **Dynamic programming**, which finds the cheapest path through the day, comes from Richard
  Bellman in the 1950s.
- The **resistance and capacity model** of a house is a standard method in building physics.

## And

The people of [Home Assistant](https://www.home-assistant.io) and [HACS](https://hacs.xyz), without
whom none of this would exist.

Product and company names belong to their owners. This project is not connected to any of them.

Did we forget you, or get something wrong? Please open an issue.
