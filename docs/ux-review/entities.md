# Entities in the demo house

Read live from the simulated demo house (`dev/demo.py`) on 18 December 2026, version 1.2.1 code,
in learning mode. Every value is simulated. The names of cars and loads ("My car", "Pool pump") are
the demo's own.

80 entities were present. Each has a name of its own (checked by
`tests/ha/test_setup.py::test_the_log_names_no_missing_translation`), and each number carries the
unit it is in (`tests/ha/test_setup.py::test_every_number_has_a_unit`).

| Platform | Key | Name | Demo value | Unit |
| --- | --- | --- | --- | --- |
| binary_sensor | `cheap_power` | HECS Power is cheap now | on |  |
| binary_sensor | `battery_runs_low` | HECS Battery will run low | off |  |
| binary_sensor | `problem` | HECS Problem | off |  |
| binary_sensor | `panel_fault` | HECS Solar panel fault | off |  |
| binary_sensor | `solar_limited` | HECS Solar held back | off |  |
| binary_sensor | `running` | Dishwasher Running | off |  |
| button | `back_to_auto` | HECS Back to automatic | unknown |  |
| button | `charge_battery` | HECS Charge battery now | unknown |  |
| button | `replan` | HECS Plan again | unknown |  |
| button | `charge_now` | My car Charge now | unknown |  |
| button | `run_now` | Pool pump Run now | unknown |  |
| button | `run_now` | Hot water Run now | unknown |  |
| button | `run_now` | Air conditioner Run now | unknown |  |
| image | `plan` | HECS Plan | a time |  |
| number | `reserve` | HECS Battery reserve | 10 | % |
| number | `car_target` | My car Charge up to | 80 | % |
| select | `household` | HECS Household | normal |  |
| select | `car_mode` | My car Charging mode | solar |  |
| select | `load_mode` | Pool pump Run mode | solar |  |
| select | `load_mode` | Hot water Run mode | solar |  |
| select | `load_mode` | Air conditioner Run mode | solar |  |
| sensor | `why` | HECS What is happening and why | Solar is running the house and filling the battery |  |
| sensor | `stage` | HECS Mode | learning |  |
| sensor | `flow_solar_house` | HECS Sun to house | 0.782 | kW |
| sensor | `flow_solar_battery` | HECS Sun to battery | 5 | kW |
| sensor | `flow_solar_grid` | HECS Sun to grid | 0.063 | kW |
| sensor | `flow_battery_house` | HECS Battery to house | 0 | kW |
| sensor | `flow_battery_grid` | HECS Battery to grid | 0 | kW |
| sensor | `flow_grid_house` | HECS Grid to house | 0 | kW |
| sensor | `flow_grid_battery` | HECS Grid to battery | 0 | kW |
| sensor | `battery_spare` | HECS Spare in the battery | 2.983 | kWh |
| sensor | `battery_action` | HECS Battery action | self_use |  |
| sensor | `runs_low_at` | HECS Battery runs low at | unknown |  |
| sensor | `plan_cost` | HECS Cost of the plan ahead | -1.372 | AUD |
| sensor | `price` | HECS Buy price | 0.1 | AUD/kWh |
| sensor | `sell_price` | HECS Sell price | 0.04 | AUD/kWh |
| sensor | `price_period` | HECS Price period | Midday saver |  |
| sensor | `next_price_change` | HECS Next price change | a time |  |
| sensor | `solar_today` | HECS Solar forecast today | 41.672 | kWh |
| sensor | `solar_left` | HECS Solar left today | 24.345 | kWh |
| sensor | `solar_tomorrow` | HECS Solar forecast tomorrow | 51.159 | kWh |
| sensor | `load_tomorrow` | HECS House usage tomorrow | 26.974 | kWh |
| sensor | `house_power` | HECS House usage now | 0.782 | kW |
| sensor | `spare_power` | HECS Spare sun now | 5.063 | kW |
| sensor | `cost_today` | HECS Cost today | 1.625 | AUD |
| sensor | `saved_today` | HECS Saved today | 0.884 | AUD |
| sensor | `cost_month` | HECS Cost this month | 147.163 | AUD |
| sensor | `saved_month` | HECS Saved this month | 187.973 | AUD |
| sensor | `cost_gap` | HECS Missed this month | 109.14 | AUD |
| sensor | `cheapest_plan` | HECS Cheapest power plan | One price all day |  |
| sensor | `capacity` | HECS Measured battery size | 13.5 | kWh |
| sensor | `round_trip` | HECS Battery efficiency | 89.758 | % |
| sensor | `margin` | HECS Safety margin | 0 | kWh |
| sensor | `trust` | HECS Trust in the forecasts | 98 | % |
| sensor | `solar_error` | HECS Solar forecast error | unknown | % |
| sensor | `load_error` | HECS House forecast error | 2.95 | % |
| sensor | `house_holds` | HECS Holds its temperature | unknown | h |
| sensor | `coast_time` | HECS Stays comfortable for | unknown | h |
| sensor | `health` | HECS Health | All good |  |
| sensor | `missed_saving` | HECS Missed yesterday | 0 | AUD |
| sensor | `plan_score` | HECS Plan score yesterday | 100 | % |
| sensor | `review` | HECS Review of yesterday | The plan was close to the best the day allowed |  |
| sensor | `car_status` | My car Status | Learning: control is off |  |
| sensor | `next_start` | My car Next start | unknown |  |
| sensor | `load_status` | Pool pump Status | Learning: control is off |  |
| sensor | `minutes_today` | Pool pump Time run today | 0 | min |
| sensor | `next_start` | Pool pump Next start | unknown |  |
| sensor | `load_status` | Hot water Status | Learning: control is off |  |
| sensor | `minutes_today` | Hot water Time run today | 0 | min |
| sensor | `next_start` | Hot water Next start | unknown |  |
| sensor | `load_status` | Air conditioner Status | Learning: control is off |  |
| sensor | `minutes_today` | Air conditioner Time run today | 0 | min |
| sensor | `comfort_advice` | Air conditioner Comfort advice | Still learning this house |  |
| sensor | `last_run_cost` | Dishwasher Last run cost | unknown | AUD |
| sensor | `last_run_energy` | Dishwasher Last run energy | unknown | kWh |
| sensor | `usual_run_energy` | Dishwasher Usual run energy | unknown | kWh |
| switch | `control` | HECS Control | off |  |
| switch | `grid_charging` | HECS Charge from the grid | on |  |
| switch | `battery_export` | HECS Sell from the battery | off |  |
| time | `ready_by` | My car Ready by | 07:00:00 |  |

Keys on cars, loads and appliances carry the part's own prefix in the entity id, for example
`wash_last_run_energy`. Buttons show `unknown` until first pressed; that is how Home Assistant
shows every button.

## Only in some houses

Eleven keys did not appear in the demo, because the demo house does not have what they need. Each
is covered by a test that sets up a house that does.

| Key | Appears when | Test |
| --- | --- | --- |
| `storm_reserve` | A storm warning entity is chosen | `tests/ha/test_battery.py::test_a_storm_fills_the_battery` |
| `second_opinion` | An AI entity is chosen for the second opinion | `tests/ha/test_second_opinion.py` (every test in it) |
| `solar_power`, `battery_power`, `battery_level`, `grid_power` | HECS talks to the inverter directly | `tests/ha/test_links.py::test_read_without_any_entity` |
| `solar_energy`, `grid_energy_in`, `grid_energy_out`, `battery_energy_in`, `battery_energy_out` | HECS talks to the inverter directly | `tests/ha/test_links.py::test_read_without_any_entity` |

`house_holds` and `coast_time` appear only when an indoor temperature sensor is chosen, and stay
unknown until HECS has learned how the house holds its heat.

## How numbers are shown

- Money uses the currency Home Assistant is set to, with two decimals.
- Buy and sell prices use three decimals, so 10c shows as 0.100 rather than 0.1.
- Power is in kW and energy in kWh. Percentages are whole numbers.
- A number HECS does not know yet shows as unknown, and the dashboard hides it.


## Added in 2.1.3

| Platform | Key | Name | Unit | Verification |
| --- | --- | --- | --- | --- |
| sensor | `phase_monitor` | Phase monitor | State with A, V and kW in attributes | Optional. Busiest monitored line, missing data status and home charging observations. No control actions. |
| sensor | `field_comparison` | Five-minute comparison | Home Assistant currency | Signed model advantage after matched windows, unknown before the first window |
| sensor | `room_forecasts` | Room forecasts | count | One entry per configured room, with forecast availability and comparison errors |

The original demo table above is a historical snapshot. The new sensors are
covered by the integration and template tests in `tests/ha/test_field_comparison.py`
and `tests/ha/test_views.py`.

## Added since that reading

| Platform | Key | Name | Unit | Notes |
| --- | --- | --- | --- | --- |
| sensor | `home_charge_power` | Home charging power | kW | Needs a fresh meter while the car is confirmed home. Charging history leaves out public charges. |
| switch | `evening_solar` | Evening battery top-up |  | Set for each car. Works from 15:00 to 23:00 local time when the overnight budget and the solar refill allow it. |
| switch | `morning_solar` | Top up before morning solar |  | Set for each car with a vehicle tracker and a home battery. Control needs its own opt-in and a charger HECS can control. |
| switch | `protect_peak` | HECS Protect against peak prices |  | Optional planner setting. |
| sensor | `price_forecast_error` | Price forecast error | Home Assistant currency per kWh | Plans with live prices. Off until you enable it. |
| select | `charge_for` | Charge now for |  | Set for each car HECS can start. A time or an amount of energy. |
