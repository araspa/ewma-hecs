# A pretend house to try things on

You do not need an inverter, a battery or a car to work on HECS. This folder starts a
real Home Assistant with a simulated house in it: panels, a 13.5 kWh battery, a charger
with a car, a pool pump, an air conditioner, a solar forecast that is a little wrong,
and two months of history to learn from. Nothing here can reach a real device.

The folder is not part of what HACS installs.

## Start it

Home Assistant runs on Linux and macOS. On Windows, use WSL.

```bash
python3.14 -m venv .venv && source .venv/bin/activate
pip install -r requirements-test.txt
python dev/demo.py --ready --fresh
```

Open <http://localhost:8199> and log in with `demo` / `demo`. The first start takes a few
minutes, because Home Assistant installs what it needs. Press Ctrl+C to stop.

Only the computer that runs it can open it. To open it from a phone or another computer,
add `--network` and use this computer's address in place of `localhost`. Anyone on your
network can then log in as the owner, with `demo` / `demo`. In WSL, Windows may still
keep other devices out.

| Option | What it does |
| --- | --- |
| `--ready` | Sets HECS up as well. Without it, you add HECS in the browser, as a new user would. |
| `--fresh` | Forgets everything and starts again. |
| `--city` | `canberra`, `new_delhi`, `pretoria`, `brasilia`, `lima` or `honolulu`. Without it, a new house goes where it is closest to eleven in the morning, so there is always sun to work with. A house you start again without `--fresh` stays where it was. |
| `--port` | Another port than 8199. |
| `--network` | Lets other computers on your network in. |
| `--days` | How much history to make up. The default is 60 days. |
| `--config` | Another folder than `dev/.demo`. |

Your code is copied into the demo when it starts. Stop it and start it again without
`--fresh` to try a change.

The demo replaces files in its folder, and `--fresh` empties it. So it only takes a new
or empty folder, or one that carries the `.hecs-dev-folder` mark it wrote before.
Delete a `dev/.demo` without the mark yourself.

The set-up that `--ready` uses is in `hecs_settings.json`.

## Replay a plan from a support file

The private support report and the diagnostics download hold what the last plan was made
from. This plans it again with the code in your copy. It needs Python 3.12 or newer and
nothing else: no Home Assistant and no equipment.

```bash
python dev/replay_diagnostics.py hecs-support.json
```

It prints the plan, then `same` or the first place where your copy plans something else.

| Exit code | Meaning |
| --- | --- |
| 0 | The same plan as in the file |
| 1 | A different plan |
| 2 | The file cannot be read |

Try a change with `--soc 60`, `--reserve 30`, `--capacity 10` or `--no-export`. The cars and
loads ask for what they asked for in the file.

The script reads the file as data only. Keep the file private and delete it when you are done:
it shows somebody's household. Do not copy its numbers into a test or an issue. Make up your
own that show the same fault.

For a new field in a plan's inputs, nothing is needed here. A new type of field needs an entry
in `_READ` in `custom_components/hecs/core/replay_file.py`.

## Bend reality

The simulated house has an action, `sim_house.set`. Call it under **Developer tools >
Actions** and watch what HECS does about it.

| Field | Example | What happens |
| --- | --- | --- |
| `soc` | `20` | The house battery jumps to 20%. |
| `cloud` | `0.8` | The sky is 80% cloud. At midday the panels make about half as much, and the forecasts see it too. |
| `plugged` | `false` | The charging cable comes out. The car still counts as at home, and its battery is still read. |
| `car_soc` | `50` | The car's battery jumps to 50%. |
| `dark` | `true` | The panels make nothing, as at night. |
| `meters` | `false` | Every power reading becomes unavailable. Battery levels, temperatures and controls still work, so this is not a whole inverter off the Wi-Fi. |

The helper `input_number.demo_export_limit` stands in for the inverter's export limit, in
watts. The panels are turned down so that the house never sells more than it says.

`sim_house.seed_history` writes made-up history for the number of days you ask for.
`sim_house.writes` answers with every write to the house's devices, with its time. The
list is kept over a restart, so it also has what was written while Home Assistant was
stopping.

## Check a real start, stop and crash

```bash
python dev/smoke.py            # everything, about an hour and three quarters
python dev/smoke.py battery    # only the checks with "battery" in their name
python dev/smoke.py loads car  # several at once
```

This starts its own Home Assistant on port 8198 and checks what the simulated inverter,
charger and switches were really told. Among other things:

- nothing is touched until somebody turns control on;
- a request from a person is carried out straight away and stops at its target;
- the battery goes back to its normal mode when HECS is reloaded, when it is turned off,
  when Home Assistant restarts, and after a power cut;
- dead meters let go of the battery after a few minutes;
- the car, the pool pump and the hot water follow the spare sun;
- the log of every start stays free of errors, tracebacks and warnings nobody expects.

The exit code is 0 when everything passed.

The house is put in whichever city in `demo.py` has the most spare sun over the run, and
the run starts by saying how much that is.

The house is kept in `dev/.smoke`, or in the folder you name with `--config`. The test
empties it before it starts, so it only takes a new or empty folder, or one that carries
the `.hecs-dev-folder` mark it wrote before. Delete a `dev/.smoke` without the mark
yourself.

## Race a month in a few minutes

```bash
python dev/race.py             # four weeks of summer
python dev/race.py --month 7   # the same in winter
```

Three identical houses live through the same weather. The controllers are the real ones
from `custom_components/hecs/core`, and they only see a forecast that is wrong by up to a
fifth. Cost of 28 days with version 2.2.0, without the daily supply charge:

| House | January | July |
| --- | ---: | ---: |
| Timers: the battery looks after itself, the rest runs on habit | $139.66 | $310.28 |
| HECS runs the battery only | $139.79 | $287.83 |
| HECS runs the battery, the car, the pool pump and the hot water | $51.85 | $174.67 |

The car got the same energy and the pool pump ran for the same hours in all three. The
race fails when HECS gives the car or the pool pump clearly less than the timers do, or
the hot water less than half. On these prices a battery already does
well by itself in summer, and the saving comes from moving the big loads into the sun. This is
one made-up house on one made-up plan, so use the race to compare two versions of the code,
not to predict a bill.

## Which way of being careful is best

```bash
python dev/backtest.py
```

Six pretend houses live through 45 days, twice, with forecasts that are wrong the way real ones
are. Each way of planning runs on the same days, and the score is the share of the saving a
perfect plan would have made.

| Way of planning | Share of the possible saving kept |
| --- | ---: |
| No planning: sun, then battery, then grid | 0.0 % |
| Trust the forecast as it is | 95.7 % |
| One worse day, as in 1.1 | 93.3 % |
| One worse day, tuned by hindsight | 94.2 % |
| Three days, as in 1.2 | 96.0 % |
| Nine days | 95.9 % |
| Three days, tuned by hindsight | 96.0 % |

The three-day way was never behind the old way in any of the six houses. In the houses with
cheap power at night, plain trust in the forecast was one or two points ahead of everything.

Read this with care. The houses are made up. The forecast errors are the same size up and down,
which real ones are not. The forecast is not renewed during the day, and the learned safety
margin is left out. The whole gain is about four cents a day. It is enough to pick between two
ways of planning, and it says nothing about a real bill.

## Capture and check the screens

Only use a disposable simulator. The browser checks create or replace the
`hecs-review` dashboard there. The wizard changes the simulator's Energy
preferences and creates a HECS entry. Use a separate demo folder for each.
`--fresh` clears the selected folder.

Install Playwright and Pillow in the development environment. The full check
uses a local copy of `axe.min.js` from `axe-core@4.11.1`. Supply the path to
that file in the command below.

```bash
pip install playwright pillow
playwright install chromium
python dev/demo.py --ready --fresh
```

Wait for the simulator to print its login instructions: with `--ready` it prints them
once HECS has learned the history and made a plan. In a second terminal, activate the
same virtual environment and run the full check.

```bash
python dev/visual_check.py --port 8199 --axe /path/to/axe.min.js --images docs/images
```

This checks the dashboard, car and compact views in Chromium, including
keyboard access, source details, unavailable readings, narrow screens and
theme changes. It records the result in `dev/screen-review/rendered.json` and
captures eight screenshots.

| File | What to inspect |
| --- | --- |
| `dashboard.png` | Current power flows and the forecast |
| `costs.png` | Metered and modelled costs, including gaps |
| `devices.png` | Devices and temperature forecasts |
| `control.png` | Control settings and safety checks |
| `cars.png` | Charging targets, status and history |
| `compact.png` | The compact card on its Now tab |
| `plan.png` | The forecast image on its own |
| `phone.png` | The narrow dashboard in dark mode |

For a quick preview, run `python dev/screenshots.py --port 8199` instead.
It refreshes only `dashboard.png`, `cars.png`, `compact.png` and `plan.png`.
It leaves the full check's results and `control.png` alone. Inspect the
generated images before committing them.

### Check the shared tab and mobile loading

Run these checks before publishing. The CI and release workflows run them too, without
`--gallery`, which rewrites the example pictures in `docs/images`. The mobile tests use
fictional sensors and real card modules.

```bash
python -m playwright install --with-deps chromium webkit
node dev/navigation_check.mjs
python dev/home_check.py
python dev/overview_check.py --browser both  # the plan card in Chromium and WebKit
python dev/mobile_check.py --browser chromium
python dev/mobile_check.py --browser webkit
python dev/power_flow_check.py --gallery docs/images
```

To check a page that stays open across an update, save the script of the last
release and pass it: `git show v2.1.10:custom_components/hecs/power-flow.js > old.js`,
then `python dev/mobile_check.py --previous old.js`.

`python dev/home_check.py` opens the example pages in `dev/home_layouts.json`.
After a wanted change of the page, save them again with
`HECS_SAVE_PAGES=dev/home_layouts.json pytest tests/ha/test_dashboard_tab_follows_home.py`
and review the difference.

Include cold and reopened pages at phone widths. Check the card in its own
view and inside the HECS tab. A visible configuration error, missing module
or clipped reading is a failure. When checking an upgrade in the simulator,
verify that the new tab opens, the original views still resolve, and a second
load creates no duplicate. Check for an explicit location notification.

### Check setup separately

Start the wizard simulator in one terminal and run the capture command in
another after the simulator is ready.

```bash
python dev/demo.py --fresh --port 8200 --config dev/.wizard
python dev/screenshots.py --port 8200 wizard
```

The capture follows setup through the final save. It writes `wizard.png` to
`docs/images` and individual step captures to `dev/.steps`. A missing meter
review or missing saved entry makes the command fail. Stop each simulator
with Ctrl+C when finished.

### The screen review

[`dev/screen-review`](screen-review/progress.md) holds the review of the screens: its
notes, pictures, browser results and an index, `coverage.json`, of every screen, message,
entity and action.

```bash
python dev/ux_check.py
```

It compares the index with the code and fails when a part is missing from it or has not
been verified.

## Check the power flow card offline

With Playwright and Chromium installed, run this from the repository root.
It loads the shipped `power-flow.js` with synthetic readings and needs no
Home Assistant instance.

```bash
python dev/power_flow_check.py
```

The check covers 320, 390, 520 and 800 px widths, optional equipment,
keyboard access, reduced motion, W and kW, missing and stale readings,
car location and plug state. It checks both the measured totals and the
fallback using the seven flow sensors.

To refresh the synthetic example at twice the display resolution, run
`python dev/power_flow_check.py --image docs/images/power-flow.png`.
Inspect the image before committing it.
