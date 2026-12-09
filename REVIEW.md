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

## (c) Entity scope – dashboard `wohnzimmer-display` (redone 2026-12-09)

`wohnzimmer-display` is the **only** consumer this scope is checked against. The dashboards `dashboard-luftungsanlage` and `smart-pool` are obsolete and are no reason to keep anything.

How it was checked (read-only): the full dashboard config (config hash `fd3ea22c9da4f972`, 8 views, all cards are `custom:button-card` templates `homio_*`) plus the inline dashboard JS resources the templates call. The cards render through `window.HM.*` functions, which are defined in the inline resource "HM – shared logic for the Wohnzimmer wall dashboard" and extended by "HMR" (route popup, overrides `HM.poolMini`/`HM.winter`). "HMK" (kids' dashboards), "HMA" (cars) and the football card have no Smart KWL references. Both `triggers_update` lists and the JS were searched for every entity ID and every attribute this integration creates.

Consumers on `wohnzimmer-display`:
- `HM.KWL` (level + reason): used by `homio_klima` (Wohnzimmer view, "Lüftung" tile), `homio_head_lueftung` (Lüftung header) and `HM.lueftung`.
- `HM.lueftung`: the `homio_lueftung_body` card on view `lueftung`.
- `HM.alerts`: the notices list (`homio_hinweise`, `homio_meldungen_pop`) – filter reminder at ≥ 90 days.
- The current level shown everywhere is the Vallox entity `sensor.vallox_rs485_ventilation_vallox_fan_speed`, not an entity of this integration.

✔ = used on `wohnzimmer-display`, ✘ = not used. "trigger" = listed in a `triggers_update`, "JS" = read in a template/`HM` function.

| Entity | Used | Where / what is read |
|---|---|---|
| `sensor.target_fan_level` | ✔ | JS `HM.lueftung` ("· Ziel N" only when it differs from the Vallox level); trigger `homio_lueftung_body` |
| `sensor.target_fan_percentage` | ✘ | |
| `sensor.humidity_combined` | ✔ | JS `HM.lueftung` ("Luftfeuchte"); trigger |
| `sensor.humidity_low` / `sensor.humidity_high` | ✘ | |
| `sensor.co2_combined` | ✔ | JS `HM.lueftung`, `homio_head_lueftung`; triggers |
| `sensor.co2_low` / `sensor.co2_high` | ✘ | |
| `sensor.check_log` – **state** | ✘ | only listed as a trigger (re-render on every check); the state text itself is never shown |
| ↳ attribute `last_reason` | ✔ | JS `HM.KWL` → reason text (Nachtmodus / Sommerkühlung / Luftfeuchte / CO₂ / Grundlüftung) |
| ↳ attribute `change_history` | ✔ | JS `HM.lueftung` "Letzte Änderungen": first 5 entries, fields `at`, `before_level`, `after_level`, `reason` |
| ↳ attributes `target_level`, `default_level`, `base_level`, `summer_heat_active`, `last_check_lines`, `check_history` | ✘ | |
| `sensor.outside_temperature`, `sensor.incoming_temperature`, `sensor.outgoing_temperature`, `sensor.exhaust_temperature` | ✔ | JS `HM.lueftung` (Außenluft / Zuluft / Abluft / Fortluft); triggers. Mirrors of the Vallox sensors (see B5) |
| `binary_sensor.ventilation_on` | ✔ | JS `HM.KWL` → "läuft/aus", header "aktiv/aus" (not in any trigger list) |
| `binary_sensor.summer_mode_active` | ✔ | JS `HM.lueftung` "Sommermodus" (not in any trigger list) |
| `binary_sensor.night_mode_active` | ✔ | JS `HM.lueftung` "Nachtmodus" (not in any trigger list) |
| `binary_sensor.smart_kwl_manual_override_active` | ✔ | JS `HM.KWL`, `HM.lueftung` (shows Start vs. Cancel button); triggers |
| `sensor.smart_kwl_manual_override_until` | ✔ | JS `HM.KWL` → "Manuell bis HH:MM" (not in any trigger list) |
| `sensor.smart_kwl_manual_override_level` | ✘ | the dashboard reads the number entity instead |
| `sensor.smart_kwl_external_manual_hold` | ✘ | |
| `number.smart_kwl_manual_override_level` | ✔ | JS `HM.lueftung` +/- buttons (`number.set_value`, 1–8); trigger |
| `number.smart_kwl_manual_override_duration` | ✔ | JS `HM.lueftung` +/- buttons (`number.set_value`, 1–24 h); trigger |
| `button.smart_kwl_apply_manual_override` | ✔ | "Start Override" (`button.press`) |
| `button.smart_kwl_cancel_manual_override` | ✔ | "Zurück auf Automatik" (`button.press`, only shown while an override is active; the entity is `unavailable` otherwise) |
| `button.smart_kwl_filters_cleaned` | ✔ | "Filter gereinigt" (`button.press`) |
| `sensor.smart_kwl_filter_days_since_cleaning` | ✔ | JS `HM.lueftung` filter panel, `HM.alerts` reminder at ≥ 90 days; triggers |
| `sensor.smart_kwl_filter_last_cleaned` | ✔ | JS `HM.lueftung` "(DD.MM.YYYY)" next to the days (state only) |
| `sensor.smart_kwl_filter_days_remaining` | ✘ | |
| `sensor.smart_kwl_filter_months_remaining` | ✘ | |
| `sensor.smart_kwl_filter_cleaning_status` | ✘ | the dashboard computes its own 90-day threshold |
| `sensor.smart_kwl_filter_lifetime_source` | ✘ | |
| `fan.manual_fan_level` | ✘ | not on the dashboard; possibly used by Assist/voice (see B3) |

Services: this integration registers no services (no `services.yaml`), so there is nothing to check there.

Summary: 20 of 32 entities are used. Of `sensor.check_log` only the attributes `last_reason` and `change_history` are used, not the state and not the other 6 attributes. Compared with the old `dashboard-luftungsanlage` scope, the `check_log` attributes `target_level` and `default_level` are no longer needed; everything else stays the same.

### Removal / simplification candidates (suggestions only, no changes made)

1. **Remove 5 unused diagnostic sensors:** `sensor.target_fan_percentage`, `sensor.humidity_low`, `sensor.humidity_high`, `sensor.co2_low`, `sensor.co2_high`. If the thresholds are still wanted for debugging, put them into `sensor.check_log` attributes.
2. **Remove 4 unused filter sensors:** `sensor.smart_kwl_filter_days_remaining`, `sensor.smart_kwl_filter_months_remaining`, `sensor.smart_kwl_filter_cleaning_status`, `sensor.smart_kwl_filter_lifetime_source`. The Wohnzimmer dashboard does not show the Vallox service counter at all and applies its own 90-day rule to `filter_days_since_cleaning`. If they are removed, the service-counter tracking in the controller (`filter_lifetime_entity`, months × 30) can go too, unless a reminder threshold should move into the integration.
3. **Remove 2 unused override sensors:** `sensor.smart_kwl_manual_override_level` (the dashboard uses the number entity) and `sensor.smart_kwl_external_manual_hold` (always `none`; see 6).
4. **Slim down `sensor.check_log`:** keep `last_reason` and `change_history` (the dashboard needs `at`, `before_level`, `after_level`, `reason` per entry, and only 5 entries; 50 are kept). Drop `target_level` (= `sensor.target_fan_level`), `default_level`, `base_level`, `summer_heat_active`, `last_check_lines` and `check_history`, or put the debug lists behind a debug option (B7). The long state string is not shown; it could become the short reason. Keep the state changing on each check, because the dashboard uses `check_log` as a re-render trigger, or add `sensor.target_fan_level` instead.
5. **`fan.manual_fan_level`:** not on the dashboard. Keep it only if it is used by voice/Assist or automations (then fix B3); otherwise remove it. Needs a decision.
6. **Dead logic (unchanged from the first review):** the legacy external increase/decrease hold is never armed. Remove its branches in `_apply_manual_constraints`, the `external_manual_hold` values and the unused option `manual_increase_hold_hours`, or use that option for the hardware hold. Needs a decision.
7. **Temperature mirrors (B5):** all four are shown, so keep them, or point the dashboard at the Vallox source sensors directly and remove the mirrors (dashboard edit needed). The mirrors only refresh about every 60 s.
8. **Dashboard side (not integration code):** `binary_sensor.ventilation_on`, `summer_mode_active`, `night_mode_active` and `sensor.smart_kwl_manual_override_until` are read but not listed in any `triggers_update`. They usually change together with `sensor.check_log` and are refreshed that way, but adding them would make the cards update reliably.
9. `_compute_target` reads options/data about 15 times per run via `_config()`. Caching the parsed config once is enough, because the entry is reloaded on any options change.
10. **Bundled dashboards:** `dashboard/smart_kwl_checks_card.yaml` and `dashboard/smart_kwl_mushroom_dashboard*.yaml` (v1–v3) are old layouts and are obsolete with `wohnzimmer-display`. They can be removed from the repo; `custom_components/smart_kwl/www/smart_kwl_diagram.svg` too, if nothing else uses it.

Net effect if 1–4 are accepted: 11 fewer entities and 6 fewer `check_log` attributes, with no visible change on `wohnzimmer-display`. A release with these removals needs "Dashboard notes" listing each removed entity and attribute.

## (e) Cleanup per user decisions – status per item (2026-12-09, HANDOFF request 6, no release)

Implemented on `main` without a tag. Released later together with any further changes; see `CHANGELOG.md` → `## [Unreleased]`.
Checked with `python3 -m py_compile`, `json.tool`, and a local smoke test of the controller against stubbed HA objects (own write, hardware increase/decrease, HA-UI change, cancel, expiry, dashboard override, coalescing). **Not yet tested on the real Vallox unit** – the B1/B2/(c)6 timing should be watched after the next install.

| Item | Status | Notes |
|---|---|---|
| B1 serialize/coalesce | done | `_async_recalculate` runs at most one recalculation at a time; requests during a run collapse into one follow-up run (forced if any request was). All fan writes (recalculation and "Apply Manual Override") share one `asyncio.Lock`. |
| B2 Context for own writes | done | Every fan service call gets its own `Context`; its id is remembered (last 20). A fan state change with that context (or that parent) is never a hardware change. `user_id`/`parent_id` is still checked to tell the control unit (no user, no parent) apart from HA users/automations, which stay "not hardware" (as before). The `_last_commanded_level` and 30-second guards stay as a fallback, because the Vallox climate entity may report our level only with the next poll, which has a fresh context. |
| B3 | moot | `fan.manual_fan_level` removed. |
| B4 `_attr_object_id` | done | Removed from all platforms. Entity IDs are kept by the entity registry (unique_ids unchanged). |
| B5 temperature mirrors | done | Each mirror tracks its source entity and updates immediately. Unit falls back to °C while the source is not loaded. |
| B6 device/state classes | done | `sensor.humidity_combined` (humidity, %), `sensor.co2_combined` (CO2, ppm), the 4 temperature mirrors (temperature), `sensor.smart_kwl_filter_days_since_cleaning` (duration, d), all `state_class: measurement`. Not done for `number.smart_kwl_manual_override_duration` (the dashboard writes it with +/- buttons; a duration class would allow unit conversion in the UI). HA may offer to fix statistics metadata once. |
| B7 debug check log | done | New option "Debug: keep detailed check log" (`debug_check_log`, default off). Only when on are `last_check_lines`/`check_history` built and exposed on `sensor.check_log`. The per-check detail strings are still formatted (cheap) but discarded when off. |
| B8 timezone-aware `last_cleaned` | done | Stored with `dt_util.now()`; storage minor version 2 migrates naive values (interpreted as HA local time). Display format `DD-MM-YYYY` unchanged. |
| B9 night mode | no change | Comment added in `_compute_target`: humidity/CO2 are intentionally ignored at night. |
| (c) 1 | done | Removed `sensor.target_fan_percentage`, `sensor.humidity_low`, `sensor.humidity_high`, `sensor.co2_low`, `sensor.co2_high`. |
| (c) 2 | done | Removed `sensor.smart_kwl_filter_days_remaining`, `sensor.smart_kwl_filter_months_remaining`, `sensor.smart_kwl_filter_cleaning_status`, `sensor.smart_kwl_filter_lifetime_source`, the service-counter tracking and the option `filter_lifetime_entity` (an old stored value is ignored). Kept `filter_days_since_cleaning`, `filter_last_cleaned`, `button.smart_kwl_filters_cleaned`. |
| (c) 3 | done | Removed `sensor.smart_kwl_manual_override_level` and `sensor.smart_kwl_external_manual_hold`. |
| (c) 4 | done | `sensor.check_log` attributes: only `last_reason` and `change_history` (max 5 entries, fields `at`, `before_level`, `after_level`, `reason`). State is now `<check timestamp> \| <action line>` (max 255 chars), so it changes on every check. |
| (c) 5 | done | `fan.manual_fan_level` and the `fan` platform removed. |
| (c) 6 hardware button = manual override | done | See below. Dead external increase/decrease hold branches removed. |
| (c) 9 parse config once | done | `KwlConfig.from_entry` parses data/options once per setup (the entry reloads on every options change). |
| (c) 10 bundled dashboards | done | Deleted `dashboard/*.yaml` and `custom_components/smart_kwl/www/smart_kwl_diagram.svg` (no code registered or referenced them; the integration `www/` folder is not served). README updated. |
| extra | done | Registry entries of the removed entities are deleted at setup, so they do not stay as "unavailable". `strings.json`/`translations/en.json` were out of sync (options step lacked the summer-heat fields); now identical. |

### (c) 6 – hardware button presses: difference to the behaviour since 0.1.29

| | Before (0.1.29 – 0.5.2) | Now |
|---|---|---|
| Effect | "Floor": automation could raise above the selected level but not go below it | Fixed level, exactly like the dashboard override |
| Duration | option `manual_override_default_hours` | option `manual_increase_hold_hours` (default 2 h; label now "Override duration after a fan level change on the control unit") |
| Increase vs. decrease | both a floor | identical: timed override at the selected level |
| Restart of HA | hold lost | override persisted and restored (same store as the dashboard override) |
| Press while a dashboard override is active | ignored: the dashboard level was enforced again | the new press replaces the override (new level, new 2 h) |
| `last_reason` | `manual_hardware_override_floor` or the automatic reason | `manual_override` |
| Cancel button | worked | works (same path) |
| `change_history` | entry with reason `manual_hardware_increase`/`_decrease` | unchanged |

Remaining suggestion: `sensor.smart_kwl_manual_override_until` keeps showing its last value after an override ends (restore fallback in the sensor). The dashboard only shows it while the override is active, so it was left unchanged.
