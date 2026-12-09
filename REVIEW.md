# Smart KWL – code review (2026-12-09)

Scope: `custom_components/smart_kwl/` at v0.5.2 on `main`. Goal: optimize code and performance with the same functionality.
No version bump, no release. Entity IDs, unique_ids, names, states, dashboard attributes, config entry data/options and stored data are unchanged.

## (a) Fixes made

| # | File / function | What changed | Why |
|---|---|---|---|
| A1 | `controller.py` `_async_handle_state_event`, `_async_post_start_check`, `_schedule_recalculate` | Marked `@callback`; scheduling now uses `hass.async_create_task(...)` instead of `hass.add_job(...)`. | Plain (non-`@callback`) sync functions passed to `async_track_state_change_event` / `async_call_later` run in the **executor thread pool**. The handler wrote `_last_fan_change_hardware` and read config from a worker thread, which races with the event-loop code that reads the flag (hardware-change detection). Running it on the event loop gives a fixed order: the flag is set, then the recalculation is queued. Control logic is unchanged. |
| A2 | `controller.py` `_apply_manual_constraints` | `hass.add_job(store.async_clear_override())` → `hass.async_create_task(...)`. | This already runs on the event loop; `add_job` is the thread-safe wrapper and only adds overhead. |
| A3 | `controller.py` `_async_recalculate` → `_update_filter_status()` | Filter status is now recomputed on every check (default every 60 s and on tracked state changes). | **Bug:** filter values were only computed at startup and when "Filters Cleaned" was pressed. `sensor.smart_kwl_filter_days_since_cleaning` (on the dashboard) stopped counting until the next HA restart, and `filter_months_remaining` / `filter_days_remaining` ignored updates from the Vallox service counter, even though the controller tracks that entity. The calculation is cheap (one state read and date arithmetic). |
| A4 | `controller.py` `_update_filter_status` | A corrupt `last_cleaned` value in storage now gives `days_since = None` instead of raising `ValueError`. | The formatting step below already handled this case; the days calculation did not. Now that it runs on every check (A3), an exception would have stopped fan control. |
| A5 | `controller.py` `status` property | Returns a read-only `MappingProxyType` view instead of `dict(self._status)`. | About 30 entities read `controller.status` on every state write; each call copied the whole dict, including the history lists. All callers only use `.get()`. |
| A6 | `controller.py` `_notify_listeners` | Removed; `async_mark_filters_cleaned` uses `_notify()` like every other path. | Duplicate code. Its only difference was silently swallowing listener exceptions. |
| A7 | `sensor.py` `SmartKwlCheckLogSensor` | `_unrecorded_attributes = {"last_check_lines", "check_history", "change_history"}`. | These lists (up to 10 check runs of about 15 lines each, plus 50 change events) were written to the recorder database on every check, typically once a minute. They stay in the live state, so the dashboard's `change_history` table works as before; only the database history of these attributes is no longer stored. `target_level`, `default_level`, `base_level`, `summer_heat_active` and `last_reason` are still recorded. |
| A8 | `__init__.py` `async_unload_entry` | Stop and remove the controller only if the platforms actually unloaded. | Before, a failed platform unload still stopped the controller, which left loaded entities attached to a dead controller (the fan would no longer be controlled). |

Checked: `python3 -m py_compile` on every module, plus a scan for undefined names (none).

## (b) Suggestions not implemented (need a decision)

| # | Where | Suggestion | Benefit | Risk |
|---|---|---|---|---|
| B1 | `controller.py` `_async_recalculate` | Serialize recalculations (an `asyncio.Lock`, or coalesce: at most one queued run). Every tracked state change starts a full recalculation task, and `_apply_fan_level_with_verification` sleeps 1 s per attempt, so several runs can overlap and send concurrent `set_fan_mode` calls. | Fewer duplicate writes to the Vallox; simpler reasoning. | The current hardware-change detection relies partly on runs that overlap during the sleep (`_last_commanded_level` guard). Serializing changes timing, so it should be tested on the real unit. |
| B2 | `controller.py` `_async_handle_state_event` | Detect "hardware" changes by remembering the `Context` of our own service calls (`async_call(..., context=ctx)`) and comparing `new_state.context.id`, instead of the heuristic `user_id is None and parent_id is None`. | Controller writes also have `user_id=None`/`parent_id=None`, so today they look like hardware changes and are only filtered out by the level/30-second-window guards. Context matching is exact. | Changes the override detection logic, so it should be tested with the physical control panel. |
| B3 | `fan.py` `SmartKwlManualFan.is_on` | `current_level() is not None` is True even when the fan reports `off` (level 0). It should probably be `level not in (None, 0)`. | Correct `fan.manual_fan_level` state. | Changes a visible state, and the intent is unclear. |
| B4 | all platforms | `_attr_object_id` is not a Home Assistant attribute and has no effect. Entity IDs come from the names (and the registry). Remove it, or switch to `has_entity_name=True` with translation keys. | Less confusion. | Switching naming scheme could change entity IDs on fresh installs; existing registry entries are kept. |
| B5 | `sensor.py` `SmartKwlTemperatureSensor` | Mirrors only refresh when the controller notifies (about every 60 s or on a tracked change). Outgoing/exhaust temperatures are not tracked. Either track the four source entities or drop the mirrors and put the source sensors on the dashboard directly. | Up-to-date values, or 4 fewer entities. | Dashboard edits needed if the mirrors are dropped. |
| B6 | `sensor.py` | Add `device_class`/`state_class` (humidity, CO2, temperature, duration) so long-term statistics and graphs work properly. | Better history and graphs. | Unit/statistics metadata changes; HA may ask to fix statistics. |
| B7 | `controller.py` `_append_check_run` | `check_history`/`last_check_lines` are built as formatted strings on every check, only for debugging. Build them only when a debug flag/option is on, or keep fewer runs. | Less CPU and memory per check. | Loses always-on diagnostics. |
| B8 | `filter_store.py` | Stores naive local `datetime.now()`. It works, but `dt_util.now()` (aware) would be consistent with the rest. | Consistency, correct around DST changes. | A storage format change needs a migration of existing values. |
| B9 | `controller.py` `_compute_target` | Night mode ignores sensor demand completely (target = night/default level, capped by night max), so high humidity or CO2 at night does not raise the fan. | Clarify whether this is intended. | Changes ventilation behaviour at night. |

## (c) Entity scope – dashboard `dashboard-luftungsanlage`, view 0 "Overview" (`smart-kwl`)

✔ = used on view 0, ✘ = not used there.

| Entity | Used | Notes |
|---|---|---|
| `sensor.target_fan_level` | ✔ | gauge + graph |
| `sensor.target_fan_percentage` | ✘ | duplicate of the level, as % |
| `sensor.humidity_combined` | ✔ | |
| `sensor.humidity_low` / `sensor.humidity_high` | ✘ | configured thresholds of the worst sensor |
| `sensor.co2_combined` | ✔ | |
| `sensor.co2_low` / `sensor.co2_high` | ✘ | configured thresholds |
| `sensor.check_log` | ✔ | state + attributes `target_level`, `default_level`, `last_reason`, `change_history` |
| ↳ attributes `base_level`, `summer_heat_active`, `last_check_lines`, `check_history` | ✘ | debug only |
| `sensor.incoming_temperature`, `sensor.outgoing_temperature`, `sensor.outside_temperature`, `sensor.exhaust_temperature` | ✔ | mirrors of the Vallox sensors |
| `binary_sensor.ventilation_on` | ✔ | |
| `binary_sensor.summer_mode_active` | ✔ | |
| `binary_sensor.night_mode_active` | ✔ | |
| `binary_sensor.smart_kwl_manual_override_active` | ✔ | |
| `sensor.smart_kwl_manual_override_until` | ✔ | |
| `sensor.smart_kwl_manual_override_level` | ✘ | same information as the number while active |
| `sensor.smart_kwl_external_manual_hold` | ✘ | |
| `number.smart_kwl_manual_override_level`, `number.smart_kwl_manual_override_duration` | ✔ | |
| `button.smart_kwl_apply_manual_override`, `button.smart_kwl_cancel_manual_override` | ✔ | |
| `button.smart_kwl_filters_cleaned` | ✔ | |
| `sensor.smart_kwl_filter_days_since_cleaning` | ✔ | |
| `sensor.smart_kwl_filter_last_cleaned` | ✔ | |
| `sensor.smart_kwl_filter_days_remaining` | ✘ | derived from the Vallox service counter (`months × 30`) |
| `sensor.smart_kwl_filter_months_remaining` | ✘ | copy of the Vallox service counter (the dashboard uses the Vallox sensor directly) |
| `sensor.smart_kwl_filter_cleaning_status` | ✘ | |
| `sensor.smart_kwl_filter_lifetime_source` | ✘ | only shows the configured entity ID |
| `fan.manual_fan_level` | ✘ | exposed to Assist (conversation); see B3 |

### Removal / simplification candidates (no changes made yet)

1. Remove `sensor.target_fan_percentage`, `sensor.humidity_low/high`, `sensor.co2_low/high` (5 entities). If the thresholds are still wanted for debugging, move them into attributes of `sensor.check_log`.
2. Remove `sensor.smart_kwl_filter_lifetime_source`, `sensor.smart_kwl_filter_months_remaining` and `sensor.smart_kwl_filter_days_remaining`. The dashboard already shows `sensor.vallox_rs485_ventilation_ventilation_service_counter` directly. `sensor.smart_kwl_filter_cleaning_status` could become an attribute of `filter_days_since_cleaning`.
3. Remove `sensor.smart_kwl_manual_override_level` and `sensor.smart_kwl_external_manual_hold`, or merge them into attributes of `binary_sensor.smart_kwl_manual_override_active`.
4. Decide on `fan.manual_fan_level`: it is exposed to Assist, so it may be used by voice. Keep it if so (and fix B3); otherwise remove it.
5. Drop the debug attributes `check_history`/`last_check_lines` (or put them behind a debug option). Together with A7 this removes most of the per-check work.
6. Logic simplification: the legacy "external increase/decrease hold" (`_external_increase_*`, `_external_decrease_*`) is never armed. Only the hardware override sets holds, and every path that could set them was removed. The branches in `_apply_manual_constraints` that handle them are dead and can be deleted, along with the `increase`/`decrease` values of `external_manual_hold`. As a result, the option `manual_increase_hold_hours` (config flow: "manual increase hold hours") is imported by the controller but never used. The hardware override always uses `manual_override_default_hours`. Either remove the option or use it for the hardware hold. This needs a decision.
7. `_compute_target` reads options/data about 15 times per run via `_config()`. Caching the parsed config once in `__init__` is enough, because the entry is reloaded on any options change.

Net effect if 1–3 are accepted: about 10 fewer entities, all removed ones unused on the dashboard. A release with these removals needs "Dashboard notes" listing each removed entity.
