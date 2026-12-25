# Dashboard and setup review

This review was made for version 2.1.5. Its [index](coverage.json) follows the code: the checks
fail when a part of HECS is missing from it.

Start with one question. **How much solar is reaching the grid?** The first view shows
home demand, battery level, solar reaching the grid and cost today. These
are separate readings. In a worked example, 6.4 kW of solar supplies 0.531 kW
to the house and 5 kW to the battery. The remaining 0.869 kW reaches the
grid. Using 5.869 kW as freely available power would count the battery's
share again. The diagram uses power in kW. A forecast uses average power
over an interval, so 2 kW for half an hour is 1 kWh.

[See the new views](../dashboard.md) · [Before and after](comparison.png) ·
[Review index](coverage.json) · [Browser results](rendered.json)

## Decisions and evidence

The [Ossmium design overview](https://medium.com/@ossmiumteam/what-is-ux-xd-uxd-ued-ui-cx-ixd-uxe-ia-sd-and-whats-the-dif-e37a37e14ab3)
and [Morville's honeycomb](https://semanticstudios.com/user_experience_design/)
helped separate the jobs of layout, interaction, trust and recovery. The
[Unslop](https://github.com/heydamir/unslop/tree/7b01aa91a3f0074dadc00d6d4b3d098ab12dcbfd)
review prompts by Damir Sokolovsky, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), were adapted to
check the wording, visual hierarchy and controls of a Home Assistant card.

| Quality | Decision | Check |
| --- | --- | --- |
| Useful | Separate today's live readings from the 36-hour forecast and matched costs. | A bill estimate never stands in for a meter reading. |
| Usable | One question per section. Group advanced setup fields under a summary. | Start the wizard, skip optional setup and check the saved mode. |
| Findable | Put mode first, then navigation, the decision and its evidence. Use the same order on a phone. | Select a reading, open its Home Assistant history, press Escape and check focus. |
| Credible | Show units, time zone, matched intervals, missing data and price direction. | Check a negative rate, zero, stale data and a cost increase. |
| Accessible | Pair colours with text and distinct line styles. Offer keyboard steps and an interval table. | Compare the final interval with the plan, including the battery action. |
| Desirable | Use one type scale, quiet surfaces and a consistent highlight. Avoid continuous animation. | Review narrow screens, light and dark themes and forced colours. |
| Valuable | Let a household compare before it hands over control. | Keep the comparison empty when no intervals match. Explain what was held fixed. |

A [65-participant study of energy visualisations](https://www.sciencedirect.com/science/article/pii/S1071581921000781)
distinguished comparing aggregate use from finding when consumption occurs.
Here, compare totals on Costs and inspect timing on Now. The study did not
test HECS. The layout review also used [WCAG 2.2](https://www.w3.org/TR/WCAG22/),
[W3C cognitive accessibility guidance](https://www.w3.org/TR/coga-usable/) and
[guidance for complex graphics](https://www.w3.org/WAI/tutorials/images/complex/).
Predictable sections, fewer initially visible fields, short instructions and
a remembered section within a tab reduce the need to hold context in memory.

## Patterns from other energy tools

| Reference | What we took from the review |
| --- | --- |
| [Power Flow Card Plus](https://github.com/flixlix/power-flow-card-plus/tree/622ba82a67e3fa40ef1df6a72562af50e55bef94) and [Sunsynk](https://slipx06.github.io/sunsynk-power-flow-card/) | Anchor each flow to named endpoints. Show direction and an exact reading without relying on movement. Leave small flows in the full list. |
| [HAEO forecast card](https://github.com/hass-energy/haeo/blob/95a32ddb08e216b45086bfae31462ea87be2ed80/frontend/haeo-forecast-card/README.md) and [Predbat](https://springfall2008.github.io/batpred/what-does-predbat-do/) | Align the price, battery and power tracks by time. Keep assumptions and actions close to the plan. |
| [ApexCharts Card](https://github.com/RomRider/apexcharts-card) and [evcc](https://github.com/evcc-io/evcc) | Retain access to exact values. Put current charge, target and deadline next to charging decisions. |
| [Home Assistant custom cards](https://developers.home-assistant.io/docs/frontend/custom-ui/custom-card/) | Bundle the component locally, use native entity dialogs and retain the existing dashboard generator as a fallback. |

## Reproducible checks

The previous layout in commit `2f1811e` put the entire Energy view in one
scroll. The new opening section fits more of the decision on one screen.
These are content heights in CSS pixels from a Chromium simulator. The old
bottom coordinates exclude the 56 px toolbar here. The new values measure
the card itself. Live values, labels and wrapping can change the results.

| View and width | Previous | New opening section |
| --- | ---: | ---: |
| Energy at 1366 px | 3080 | 1175 |
| Energy at 390 px | 5609 | 1432 |
| Cars at 390 px | 1490 | 1516 |
| Compact card at 320 px | 3591 | 1416 |

Cars keeps the charge controls and history together, which takes slightly
more room on a phone. The Energy measurements describe the opening section.
Costs, Devices and Control still have their own content.

Setup starts with the essential fields and shows advanced choices on request.
For the tested configuration, the first house form went from 16 visible
fields to two. A fixed tariff went from ten to five, a live tariff from
twelve to seven, car setup from 22 to twelve and air conditioning from
fourteen to ten. Expand the relevant group to check all settings. The
[setup capture](../images/wizard.png) and flow tests cover the main route,
alternative answers, skipped optional steps and outdated edits.

1. Follow the [developer guide](../../dev/README.md) to run a disposable
   demo, take the setup screenshots and run `dev/visual_check.py`. Only
   simulator images belong here. Review the generated files before committing.
2. The browser run opens Energy, Cars and the compact card at three sizes.
   It checks 27 layouts plus dark mode, forced colours and enlarged text.
   Nineteen axe-core scans cover the cards at the narrowest and widest
   widths and the dark opening view. Keyboard checks open and dismiss
   native dialogs, return to the source, step through a plan and revisit a
   selected section. Simulated changes include loss of connection, a late
   safety action, a switch to Watch only and both signs of the cost result.
3. Review the screenshots and results. Run `python dev/ux_check.py --record-rendered`
   and then `python dev/ux_check.py`. The index checks the inventory, evidence
   references and the current browser module fingerprint. Run the Python
   tests separately. A reference alone cannot demonstrate current behaviour.
4. Keep the existing dashboard until the new one has been checked. Request
   `classic: true` on the generation action for the original card layout.
   A dashboard change does not transfer control.

A failed charging simulation also exposed a power allocation error. An
appliance finishing its minimum run still draws power. The regression
tests in [test_order.py](../../tests/ha/test_order.py) check what remains
for a car and when it can increase its current.

## What remains to measure

The [HEART framework](https://research.google/pubs/measuring-the-user-experience-on-a-large-scale-user-centered-metrics-for-web-applications/)
informs a short task study. Ask people to identify export power, find the
next price change, explain a negative saving and locate a charge target.
Record first-attempt success, wrong turns, recovery and confidence. Compare
the same tasks and fixtures with the earlier layout. Include keyboard,
screen-reader and magnification users, and people with attention differences.

The checks above cover software behaviour. They do not establish task success
rates with people, accessibility conformance, a competitive ranking or a
household saving. The matched comparison also needs a representative
[billing period and meter review](../field-comparison.md).

---

# Historical review, version 1.2.1

The images and coverage totals below describe the older release. Use the
newer review and its index above instead.

A review of everything a person meets in HECS: the setup wizard, the settings, the cars, loads,
appliances and plans you add, every message, repair, alert, action and voice answer, every
entity, the dashboard, the control card and the guides. It was done on 18 and 19 December 2026.

Every screenshot here comes from the simulated demo house (`dev/demo.py`) or the wizard test
house. None comes from a real home, and no real inverter, battery or car was used.

## How to check it

```
python dev/ux_check.py
```

It finds every part of HECS a person can meet straight from the code, and compares that list
with [coverage.json](coverage.json). It exits with 1 and names each gap if any part is missing
from the index, listed twice, not yet verified, verified without evidence, or verified with
evidence that does not exist. A guide alone does not count as proof: each verified part needs a
test that runs or a screenshot someone looked at. `tests/core/test_ux_check.py` proves the
checker finds each kind of gap.

## Journeys walked

1. **First setup**, on a fresh house: every wizard step from "What do you have?" to the alerts,
   with the help text read on each. See [wizard.jpg](wizard.jpg).
2. **Changing things later**: the settings menu, each settings page, and the parts menu. See
   [settings-and-parts.jpg](settings-and-parts.jpg).
3. **Adding parts**: a car, a pool pump, an appliance and a plan to compare, including the error
   shown when something needed is left out.
4. **Living with it**: the Energy dashboard and the control card on desktop, phone (390 px) and
   a small phone (320 px), in light and dark.
5. **Something goes wrong**: the card with a problem forced on, to see the warning box. See
   [needs-you.jpg](needs-you.jpg).
6. **Every entity read live** from the demo house. See [entities.md](entities.md).

## What was found and fixed

| Found | Fixed |
| --- | --- |
| After a restart that missed a day, yesterday's review stayed empty | The catch-up now writes a review for the newest day |
| Tiles for numbers HECS did not know yet said "Unknown" | They stay hidden until there is a number |
| Flows carrying no power filled the card with zeros | A flow shows only while it carries power |
| A switch in the control card's heading turned everything on in one tap | Removed. Each switch is on its own row |
| On the Energy dashboard, one tap on a switch or button tile's icon turned control on or pressed the button, and screen readers had no name for that icon | Icons on switch and button tiles do nothing now; tapping the tile opens the switch or button |
| The "charge battery now" and "back to automatic" buttons sat in a separate strip | Moved into the Control block, with the switches they belong with |
| Status words were long and cut off on phones | Shortened, for example "Learning: control is off" |
| Prices in the setup summary had no unit | They read "52c per kWh" |
| A 10c price showed as 0.1 | Prices show three decimals: 0.100 |
| "Missed savings" was unclear about the period | "Missed this month" and "Missed yesterday" |
| Ticks and warning signs were drawn with emoji | Words, and Home Assistant's own yellow warning box titled "Needs you" |
| "Battery reserve" and "Comfort advice" were cut off at 320 px | The card says "Reserve" and "Advice". The entities keep their full names |
| Some setup errors and the appliance edit screen had no test | Tests added for each |
| Eighteen numbers had no test that named them | A test now checks that every number has its unit and is a number |

## Before and after

- [dashboard-before-after.jpg](dashboard-before-after.jpg): the Energy dashboard, light and dark.
- [card-before-after.jpg](card-before-after.jpg): the control card on a phone, light and dark.
- [phone-320.jpg](phone-320.jpg): both at 320 px, after.
- [needs-you.jpg](needs-you.jpg): the warning box, light and dark, desktop and 320 px. The problem
  was forced on for the picture, so the box says "All good" here.
- [wizard.jpg](wizard.jpg) and [settings-and-parts.jpg](settings-and-parts.jpg): every screen.

## Decisions

- **The plan picture stays tappable.** On a phone it is small, and tapping it is the only way to
  see it full size. Home Assistant gives it a broken role (see Limits).
- **The Energy dashboard keeps two tiles a row on phones.** At 320 px long tile names are cut
  short. The control card is the phone view and shows every name in full, so the dashboard keeps
  the layout that suits a wall tablet or a desktop.
- **Short names on the card only.** "Reserve" and "Advice" are shortened on the card, where the
  heading already says whose they are. The entities keep their full names, so history, voice
  and automations still say "Battery reserve" and "Comfort advice".

The Council (the llm-council skill) was not used. None of the decisions above changes what HECS
does with the battery or the money, and each can be undone in one line.

## Accessibility

Checked against WCAG 2.2 AA on the demo house, 19 December 2026.

| Check | How | Result |
| --- | --- | --- |
| Colour contrast | Lighthouse (axe) on the card and the dashboard | Passes on both |
| Reflow at 320 px | Screenshots, light and dark | Everything fits the width and can be reached. Limits below |
| Dark mode | Screenshots | Readable, warning box keeps its contrast |
| Keyboard | Tab through the control card | Every control is reached, in the order it is shown |
| Names for controls | Lighthouse and the tab walk | Every row HECS sends has a name. Gaps are in Home Assistant's own parts, below |
| Status not by colour alone | Review | Problems are said in words inside the warning box |

Lighthouse accessibility scores were 88 on the dashboard and 76 on the control card. Every
remaining failure is inside Home Assistant's frontend, not in what HECS sends.

## Limits

These are Home Assistant's, and HECS cannot change them from a dashboard.

- At 320 px the time picker leaves room for one letter of "Ready by", and slider rows hide their
  value. At 390 px both show in full.
- Time pickers show a seconds field. The setup form has no way to hide it.
- On the dashboard at 320 px, two-up tiles cut long names short. The control card does not.
- Lighthouse findings in Home Assistant's own parts: the slider has no name, the switch puts its
  label where the rules do not allow it, list items sit outside a list, the plan picture has
  `role="0"`, the page has no main landmark, and the page stops pinch zoom
  (`user-scalable=no`).
- The keyboard focus shows as a faint grey band on the row. It is Home Assistant's style.
- Once during the wizard walk, the browser console showed a Home Assistant frontend error,
  "Cannot read properties of undefined (reading 'addEventListener')". The wizard carried on.

And one that is ours: the screens for connecting straight to an inverter were tested against
simulated inverters only. Nothing in this review ran on real hardware.

## Unslop

The words were checked with the rules from
[unslop](https://github.com/heydamir/unslop) by Damir Sokolovsky, used under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Only the rules that fit a Home
Assistant integration were used. Home Assistant draws the spacing, colour, type and motion, so
those passes do not apply.

- Found: emoji used as status icons in six places. Replaced with words and Home Assistant's
  warning box.
- Not found: exclamation marks, hype words, all-capital labels, full stops on short labels.
- Kept in place by `tests/core/test_unslop.py`, which checks the code, the translations and every
  guide.

## Docs

Every guide and the README were checked by `tests/core/test_unslop.py::test_docs_read_plainly`,
searched for old names ("Missed savings", "Missed saving yesterday", emoji), and run through the
privacy check and gitleaks before release. [dashboard.md](../dashboard.md) now describes the
warning box, the hidden rows and the short names.
