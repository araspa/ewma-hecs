# UX review, version 1.2.1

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
