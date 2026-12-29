# Other energy managers

There are other good projects, and one of them may suit your house better. This is what their public
guides said on 26 December 2026. "Not found" means I did not find it there; it may still exist. I
compared guides, not results. As far as I know, nobody has run them all in the same house.

| | HECS | Predbat | EMHASS | HAEO | evcc | GridIQ |
| --- | --- | --- | --- | --- | --- | --- |
| **Set-up** | Home Assistant screens | Add-on or Docker, with a settings file and web screens | Add-on, Docker or Python | Home Assistant screens | Add-on or own server, with web screens | Home Assistant screens |
| **Watch without control** | Yes, and compares the plan's cost with your meter | Read-only mode | Advises; your automations act | Advises; your automations act | Suggestions only, if you choose; experimental, and needs sponsorship or your own server | For cars and heat pumps; not found for the battery |
| **What it plans** | Battery, cars, pool pump, air conditioning; hot water on spare sun or by daily minutes | Battery, cars, a hot water diverter | Battery, cars, hot water, pool, heat pumps | Battery, cars, loads that can wait | Battery and cars; heaters and sockets on spare sun or cheap power | Battery, cars, hot water, heat pumps |
| **Learns from your home** | Use, solar error, slow charging near full, room heat | Use, solar error, battery curves | Use, solar error | Use, through its companion HAFO | Use, heating, solar (experimental) | Use, solar error, battery, house heat |
| **Compares power plans on your own use** | Plans you add; three Synergy plans built in for Perth | Plans you add | Not found | Not found | Not found | UK tariffs only |
| **Storm reserve from weather warnings** | From warning sensors you choose | Yes, from a European feed you switch on | Not found | Reserve for outages, not from warnings | Not found | Not found |
| **Demand charges** | Priced in the plan; the battery covers whole half hours or none | Not found | Yes, priced in the plan | Not yet | Power limits; price not found | Not found |
| **Licence** | [Free for non-commercial use](../README.md#licence) | Free for personal use | MIT | MIT | MIT; some parts need sponsorship | Apache-2.0 |

**Where another project may suit you better:** Predbat and evcc have been used by many more homes.
evcc speaks to hundreds of chargers and meters. EMHASS and HAEO work out the lowest-cost plan with
a mathematical solver. HAEO handles several batteries in any wiring. GridIQ models heat pumps in
more detail. HECS has been tried on one real inverter so far, a Fronius GEN24, for hold and charge.
[See what has been tested](inverters.md#what-has-been-tested-on-real-equipment).
