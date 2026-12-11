# Handoff

Shared between Claude Code (code changes and releases) and Claude Cowork (installs updates, maintains dashboards).

## Last release

- Integration: Smart KWL (`smart_kwl`)
- Version: v0.7.0
- Released: 2026-12-11
- Changes and entity changes: `CHANGELOG.md` → `## [0.7.0]` → "Dashboard notes"
- Home Assistant update entity: `update.smart_kwl_update`

## Code requests

<!--
Process:
1. Claude chat writes a request here when a change needs integration code
   (one numbered entry: date, what, why, acceptance criteria). If the change
   is for a dashboard, add a "Dashboard:" line with the dashboard (url_path),
   the view, and the card to add or change (card type, entities, position).
2. A file trigger on the Mac starts Claude Code about one minute after this
   file changes (plus an hourly check) and picks up open requests.
3. Claude Code implements, releases (CLAUDE.md procedure, CHANGELOG with
   "Dashboard notes"), updates "Last release", and moves the request to
   "Done" with the version.
4. The same Claude Code run installs the release via HACS, restarts HA,
   verifies the Dashboard notes entities and applies each request's
   "Dashboard:" change. Claude chat only steps in for problems or
   dashboard work without a code change.
-->

_No open requests._

## Dashboard requests

<!--
Cowork: add a request here only when a dashboard needs something the integration
does not provide (new entity, attribute or service). One bullet per request, with
the date and what the card needs.
Claude Code: when a release delivers a request, move it to "Done" with the version.
-->

_No open requests._

## Done

1. **2026-12-09: Release v0.5.0 (marker release).** — Done in v0.5.0. From now on all changes to ha_smart-kwl are made through Claude Code; v0.5.0 marks that.
   - No functional changes beyond what is already on `main` since the last release.
   - `manifest.json` version `0.5.0`; CHANGELOG `## [0.5.0] - <release date>` with `### Changed` (maintenance via Claude Code, CI validation + tag-based release workflow, MIT license, HANDOFF.md, Dashboard notes required per release) and `### Dashboard notes`: "No new, renamed or removed entities."
   - Make sure `RELEASE_NOTES_v0.2.2.md` in the repo root is not used for the v0.5.0 release (the workflow prefers a RELEASE_NOTES file if one matches).
   - Done when: v0.5.0 GitHub release exists, Validate + Release workflows passed, "Last release" above updated.
2. **2026-12-09: Release v0.5.1 (process test, no changes).** — Done in v0.5.1. Test of the chat → HANDOFF.md → Claude Code → HA install process, requested from Claude chat.
   - No code changes. Only `manifest.json` version `0.5.1` and CHANGELOG `## [0.5.1] - <release date>` with `### Changed`: "Process test release, no functional changes." and `### Dashboard notes`: "No new, renamed or removed entities."
   - Done when: v0.5.1 GitHub release exists, Validate + Release workflows passed, "Last release" above updated, v0.5.1 installed in HA (installed_version v0.5.1) and the install result noted under "Last release".
3. **2026-12-09: Release v0.5.2 (process test, no changes).** — Done in v0.5.2.
   - What: No code changes. Bump `manifest.json` version to `0.5.2`; CHANGELOG `## [0.5.2] - <release date>` with `### Changed`: "Process test release, no functional changes." and `### Dashboard notes`: "No new, renamed or removed entities."
   - Why: Test the chat → HANDOFF.md → file trigger → Claude Code → release → HA install process end to end.
   - Done when: v0.5.2 GitHub release exists, Validate + Release workflows passed, HA Marketplace shows installed_version v0.5.2, "Last release" says "Installed in HA (...): OK".
4. **2026-12-09: Deep code review – optimize code and performance (no release)** — Done 2026-12-09, no release (fixes on `main`, no tag). Summary: 8 fixes (thread-safety of state/timer callbacks, filter day counters now update every check instead of only at startup, read-only status view instead of a copy per entity write, check-log debug lists excluded from the recorder, unload only stops the controller when platforms unloaded, dead code). 9 suggestions and an entity-scope table in `REVIEW.md`: about 10 entities are unused on `dashboard-luftungsanlage` view 0 and can be removed in a cleanup release; the legacy external increase/decrease hold and the `manual_increase_hold_hours` option are dead. No entity changes.
   - What: Deep code review of the whole integration (`custom_components/smart_kwl/`), main goal: optimize code and performance with the functionality kept the same.
     - Fix directly whatever you are confident is wrong (bugs, race conditions, thread-safety, wrong HA API usage, unnecessary polling/state writes, dead code, inefficient loops/listeners). Keep behaviour identical.
     - No breaking changes: keep entity IDs, unique_ids, entity names/states/attributes used by the dashboards, config entry data/options, services and stored data compatible.
     - Where you are not sure, do NOT change it: write it as a suggestion instead.
     - **No release, no version bump, no HACS install, no HA restart.** Commit and push the fixes to `main` only (no tag). A release follows later, after all changes are done.
     - Write all findings to `REVIEW.md` in the repo root (commit it): (a) fixes made, with file/function and why; (b) suggestions not implemented, with risk/benefit; (c) the items below.
   - Entity scope: the integration should only provide the data the main dashboard `dashboard-luftungsanlage` (view 0) needs. List every entity/attribute the integration creates, mark which ones that dashboard uses, and suggest (no changes yet) which entities, attributes or functionality could be removed, and where logic could be simplified/optimized.
   - Why: Optimize code and performance and reduce the integration to what is actually needed, without changing functionality; prepare decisions for a later cleanup release.
   - Done when: fixes committed and pushed to `main` without a tag, validation workflow green, `REVIEW.md` committed with sections (a) fixes, (b) suggestions, (c) entity scope; request moved to "Done" with "no release" and a short summary.
5. **2026-12-09: Code review – redo entity scope against the Wohnzimmer dashboard (no release)** — Done 2026-12-09, no release (REVIEW.md only, no tag). Summary: 20 of 32 entities are used on `wohnzimmer-display`. Removal suggestions: 5 unused diagnostic sensors (`target_fan_percentage`, `humidity_low/high`, `co2_low/high`), 4 filter sensors (`filter_days_remaining`, `filter_months_remaining`, `filter_cleaning_status`, `filter_lifetime_source`), 2 override sensors (`smart_kwl_manual_override_level`, `smart_kwl_external_manual_hold`), and 6 of 8 `sensor.check_log` attributes (only `last_reason` and `change_history` are read). `fan.manual_fan_level` and the dead external-hold logic need a decision. Net: 11 fewer entities with no visible dashboard change.
   - What: Rewrite `REVIEW.md` section (c) (entity scope) with dashboard `wohnzimmer-display` as the ONLY consumer of this integration. The dashboards `smart-pool` and `dashboard-luftungsanlage` are obsolete and are no reason to keep any entity, attribute or service. The Wohnzimmer cards are custom:button-card templates (`homio_*`) that reference entities in `triggers_update` and in JS templates; check both, including which attributes are read. Entities seen there: `sensor.check_log`, `sensor.target_fan_level`, `binary_sensor.smart_kwl_manual_override_active`, `number.smart_kwl_manual_override_level`, `number.smart_kwl_manual_override_duration`, `sensor.smart_kwl_filter_days_since_cleaning`. For every entity/attribute the integration creates, mark used/unused on `wohnzimmer-display` and suggest what could be removed or simplified. Suggestions only: no entity removals or code changes, no release, no version bump, no install.
   - Why: The user corrected the reference: only the Wohnzimmer dashboard is relevant, the two old dashboards are not.
   - Done when: `REVIEW.md` section (c) rewritten against `wohnzimmer-display`, committed and pushed to `main` without a tag; request moved to "Done" with "no release" and a short summary of the removal suggestions.
6. **2026-12-09: Cleanup per REVIEW.md decisions (no release yet)** — Done 2026-12-09, no release (on `main`, no tag, no version bump, no install). Summary: all items implemented, status per item in `REVIEW.md` section (e). 12 entities removed (11 sensors + `fan.manual_fan_level`, registry entries are deleted at setup), `sensor.check_log` slimmed to `last_reason` + `change_history` (5 entries) with a timestamped state, new debug option for the detailed log. Hardware level changes now start the normal timed manual override (fixed level, `manual_increase_hold_hours`, persisted, replaces an active override; before: a floor that a dashboard override overruled) – differences listed in `REVIEW.md` (e). Tested only against stubbed HA objects, not on the real unit: watch hardware-press detection after the next install. `CHANGELOG.md` → `## [Unreleased]` has the Dashboard notes; `wohnzimmer-display` needs no change.
   - What: Implement these items from `REVIEW.md` (numbers = REVIEW.md items):
     - (b) B1 serialize/coalesce recalculations; B2 detect own writes by `Context` instead of the user_id/parent_id heuristic; B4 remove `_attr_object_id` (entity IDs must stay unchanged); B5 track the four source temperature entities so the mirrors update immediately (keep the mirror entities); B6 add device_class/state_class (humidity, CO2, temperature, duration); B7 build `last_check_lines`/`check_history` only when a new debug option is on (default off); B8 timezone-aware `last_cleaned` with migration of the stored value.
     - B9: no change. Humidity and CO2 are intentionally ignored in night mode; add a code comment saying so.
     - (c) 1 remove `sensor.target_fan_percentage`, `sensor.humidity_low/high`, `sensor.co2_low/high`; 2 remove `sensor.smart_kwl_filter_days_remaining`, `_filter_months_remaining`, `_filter_cleaning_status`, `_filter_lifetime_source` and the service-counter tracking behind them (keep `filter_days_since_cleaning`, `filter_last_cleaned`, the Filters Cleaned button); 3 remove `sensor.smart_kwl_manual_override_level` and `sensor.smart_kwl_external_manual_hold`; 4 `sensor.check_log`: keep only attributes `last_reason` and `change_history` (max 5 entries, fields `at`, `before_level`, `after_level`, `reason`), the state must still change on every check (dashboard uses it as re-render trigger); 5 remove `fan.manual_fan_level` (so B3 is moot); 9 parse config once; 10 delete `dashboard/*.yaml` and `www/smart_kwl_diagram.svg` if unused.
     - (c) 6 hardware button presses (the user's decision): a fan level change made on the physical control unit in the house must start **the same process as the manual override from the dashboard**: `binary_sensor.smart_kwl_manual_override_active` = on, override level = the level selected on the unit, duration 2 h (use the existing option `manual_increase_hold_hours`, default 2), `sensor.smart_kwl_manual_override_until` set, the dashboard's Cancel button works, then back to automatic. Same behaviour for increase and decrease (not a "floor"). Remove the dead legacy external increase/decrease-hold branches. Own writes (B2) must never trigger this. Document in REVIEW.md if this differs from the current hardware-hold behaviour from 0.1.29.
     - No functional change beyond these items. **No release, no version bump, no install** – the release follows after all changes are done.
   - Why: User decisions on the code review (2026-12-09): optimize code, keep only what `wohnzimmer-display` needs, make hardware button presses behave like a manual override.
   - Done when: changes committed and pushed to `main` without a tag, validation green, REVIEW.md marked per item (done / not done + reason), CHANGELOG has an `## [Unreleased]` section with "Dashboard notes" listing every removed entity and attribute; request moved to "Done" with "no release".
7. **2026-12-09: Release v0.6.0 – code review cleanup** — Done in v0.6.0. Released 2026-12-09 (manifest 0.6.0, CHANGELOG `## [0.6.0]`); install result under "Last release".
   - What: Release everything on `main` since v0.5.2 as **v0.6.0** following CLAUDE.md: `manifest.json` version `0.6.0`, turn `## [Unreleased]` in CHANGELOG into `## [0.6.0] - <release date>` (keep the complete Dashboard notes), tag, push, Release workflow. Then install via Marketplace, restart HA and verify as usual. Entity check: the removed entities from the Dashboard notes are gone from the registry, all kept entities are available. No Dashboard line: Claude chat handles the dashboards.
   - Why: The user approved the release (2026-12-09 19:46); Claude chat builds the new dashboards right after the install.
   - Done when: v0.6.0 GitHub release exists, Validate + Release workflows passed, HA shows installed_version v0.6.0, the integration is loaded without errors, "Last release" says "Installed in HA (...): OK" with the entity check result.
8. **2026-12-09: Fix v0.6.0 sensor load error – release v0.6.1** — Done in v0.6.1. Released 2026-12-09: `_attr_state_class` class default + `getattr`; all entity classes register the controller listener last and ignore updates while `hass` is None; new `tests/test_entities.py` (stubbed HA, also run in the Validate workflow) creates/adds/updates/removes every entity class. Install result under "Last release".
   - What: Fix the PROBLEM from the v0.6.0 install (see "Last release"): `SmartKwlStatusSensor.async_added_to_hass` (`sensor.py:141`) reads `self._attr_state_class`, which only exists when a state_class is passed → `AttributeError`, so `sensor.target_fan_level`, `sensor.smart_kwl_manual_override_until` and `sensor.smart_kwl_filter_last_cleaned` fail to load. Use a safe default (class attribute or `getattr`). Also make sure entities that fail to be added (or are removed) unregister their controller listener, so `_handle_controller_update` never runs with `hass is None` ("RuntimeError: Attribute hass is None", `sensor.py:109`). Check all other entity classes for the same pattern. Add a test that instantiates every entity class without optional attributes. Then release **v0.6.1** (CHANGELOG `### Fixed`, Dashboard notes: "No new, renamed or removed entities."), install via Marketplace, restart HA, verify.
   - Why: The user approved the fix (2026-12-09 20:12); `sensor.target_fan_level` is used on `wohnzimmer-display`.
   - Done when: v0.6.1 released and installed; all entities from the v0.6.0 Dashboard notes "kept" list are available (incl. the 3 above), no `AttributeError`/`hass is None` errors from smart_kwl in the log after the restart; "Last release" says "Installed in HA (...): OK".
9. **2026-12-11: Debounce sensor events and write entities only on change – release v0.6.2** — Done in v0.6.2. Released 2026-12-11: sensor events (humidity/CO2/away/summer) open a 3 s window (`SENSOR_DEBOUNCE_SECONDS`, not extended by later events) that ends in one recalculation; fan-entity events, user actions, the periodic check and the post-start check run immediately as before; every recalculation cancels a pending window (it reads all current states), `async_stop()` cancels it too. `_notify()` compares what the entities show (status without `last_check_at`/`last_action_line`/`last_check_lines`/`check_history`, plus the fan state) with the last notify and calls the entity listeners only on change; `sensor.check_log` registers with `add_listener(..., always=True)`; a newly added listener always gets the next update. Control logic untouched. New `tests/test_controller.py` (real controller on stubbed HA, 9 tests). Install result under "Last release".
   - What: Performance change from the chat review of v0.6.1 (project doc "integrationen-review-2026-12-11", item K1). The ventilation control must behave exactly as today.
     1. **Debounce tracked sensor events.** `_async_handle_state_event` calls `_schedule_recalculate(force=False)` for every state change of every tracked entity (fan entity, all humidity and CO2 sensors, away sensor, summer-mode sensor). Each call starts a full `_async_recalculate_once` (running recalculations are already coalesced, but there is no debounce), so a burst of sensor updates produces one full recalculation per update. Collect state events of the humidity/CO2/away/summer sensors for a short window (2–5 s, one constant) and run ONE recalculation per window. Events of the fan entity itself (hardware/manual change detection, `_last_fan_change_hardware`) and all user actions (buttons, number entities, manual override apply/cancel, filter reset) must still be handled immediately, and the periodic `check_interval` run and the post-start check stay as they are. Cancel a pending debounce timer in `async_stop()`.
     2. **Write entities only when something changed.** `_notify()` calls every listener after every recalculation, so all entities write their state each time. Notify/write only when the data an entity shows has actually changed (status values or attributes); an unchanged recalculation should not write every entity again. `sensor.check_log` is the exception: its state contains `last_check_at` and must keep updating on every check, because the dashboard uses it as its re-render trigger. The temperature mirror sensors keep updating from their own source listeners.
     3. No functional change: same target levels, same manual/hardware override handling, same night/away/summer rules, same verification and retry. No new, renamed or removed entities, no changed attributes.
     4. Tests where possible with the existing test setup (debounce: several sensor events inside the window → one recalculation; fan-entity event → immediate; unchanged result → no listener calls except the check log).
   - Why: The user approved review item K1 on 2026-12-11 18:14: fewer recalculations and state writes when several room sensors report at the same time.
   - Done when: v0.6.2 released and installed via Marketplace, HA restarted once, "Last release" says "Installed in HA (...): OK"; tests green; CHANGELOG Dashboard notes: "No new, renamed or removed entities."; after the restart `sensor.target_fan_level`, `sensor.check_log` (state changes on every check), `sensor.humidity_combined`, `sensor.co2_combined` and the override/filter entities load and show plausible values, and the fan follows a target change as before.
10. **2026-12-11: Control rules as pure functions with unit tests (structure only) – release v0.6.3** — Done in v0.6.3. Released 2026-12-11: new HA-free `rules.py` (`compute_target`, `evaluate_sensor_group`, `apply_manual_override`, `is_night_active`, level/percentage helpers; `ControlDecision`/`ControlEvaluation`/`SensorThreshold` moved there, `KwlConfig` stays in `controller.py`). `_compute_target` is now about 25 lines (was about 120) and only collects the HA states. `tests/test_compute_target.py` (29 characterization tests, committed and green before the refactor in 7f54894) and `tests/test_rules.py` (21 per-rule tests); 66 tests green. An extra randomized comparison of the 0.6.2 and 0.6.3 controller (5000 cases: decision, detail lines, status, warnings) was identical. Install result under "Last release".
   - What: Structure change from the chat review (project doc "integrationen-review-2026-12-11", item K2), approved by the user 2026-12-11 18:14. No functional change.
     1. **Tests first.** Write tests that pin today's behaviour of `SmartKwlController._compute_target` (about 120 lines in `controller.py`): night mode (night/default level, night max, humidity/CO2 intentionally ignored), away mode, summer mode, humidity and CO2 thresholds per sensor group (`_evaluate_sensor_group`), min/max/default level bounds, manual/hardware override constraints (`_apply_manual_constraints`), the resulting `ControlDecision` (level, percentage, reason, sensor value/threshold) and the `detail_lines`. These tests must pass against the current code BEFORE the refactor.
     2. **Then move the rules** into a new HA-free module (e.g. `rules.py`) as pure functions that take plain inputs (config values, sensor readings, time, override state) and return the decision; `_compute_target` only collects the inputs from HA states and calls them. Keep `ControlDecision`/`ControlEvaluation`/`KwlConfig` where they fit best (moving them to the rules module is fine if imports stay clean).
     3. Add unit tests per rule against the new functions (incl. edge cases: missing/unavailable sensors, values exactly on a threshold, night window over midnight, override expiry).
     4. Strictly identical behaviour: same target levels, reasons, `detail_lines`/check log texts, `change_history`, entity IDs, states, attributes, options and stored data.
   - Why: `_compute_target` holds all control rules in one long method with no unit tests; pure functions make future rule changes safer and easy to test.
   - Done when: v0.6.3 released and installed via Marketplace, HA restarted once, "Last release" says "Installed in HA (...): OK"; all tests green (characterization tests written before the refactor plus per-rule tests); `_compute_target` clearly shorter; CHANGELOG Dashboard notes: "No new, renamed or removed entities."; after the restart `sensor.target_fan_level`, `sensor.check_log` (same reason texts as before), `sensor.humidity_combined`, `sensor.co2_combined` show plausible values and the fan follows the target as before.
11. **2026-12-11: Entity IDs with prefix smart_kwl_ (registry migration) – release v0.7.0** — Done in v0.7.0. Released 2026-12-11: `_async_migrate_entity_ids` in `__init__.py` renames the 11 registry entries on setup (before the platforms load; only exact old ids, taken new ids skipped with a warning); all entity classes set `entity_id` = `<domain>.smart_kwl_<object id>` for new installs (registry ids win for existing installs); comments/README use `sensor.smart_kwl_check_log`; new `tests/test_migration.py` (7 tests), 73 tests green. Install result under "Last release".
   - What: Review item K3, approved by the user 2026-12-11 18:14 ("Entity IDs ändern und alle Dashboards anpassen"). Give every entity of the integration that has no `smart_kwl_` prefix a prefixed entity_id. Current entities without prefix (live 2026-12-11 23:38):
     | old | new |
     |---|---|
     | `sensor.target_fan_level` | `sensor.smart_kwl_target_fan_level` |
     | `sensor.humidity_combined` | `sensor.smart_kwl_humidity_combined` |
     | `sensor.co2_combined` | `sensor.smart_kwl_co2_combined` |
     | `sensor.check_log` | `sensor.smart_kwl_check_log` |
     | `sensor.incoming_temperature` | `sensor.smart_kwl_incoming_temperature` |
     | `sensor.outgoing_temperature` | `sensor.smart_kwl_outgoing_temperature` |
     | `sensor.outside_temperature` | `sensor.smart_kwl_outside_temperature` |
     | `sensor.exhaust_temperature` | `sensor.smart_kwl_exhaust_temperature` |
     | `binary_sensor.ventilation_on` | `binary_sensor.smart_kwl_ventilation_on` |
     | `binary_sensor.summer_mode_active` | `binary_sensor.smart_kwl_summer_mode_active` |
     | `binary_sensor.night_mode_active` | `binary_sensor.smart_kwl_night_mode_active` |
     The entities that already have the prefix stay unchanged.
     1. Migrate the existing entity registry entries on setup (e.g. `async_migrate_entries` / `er.async_update_entity(new_entity_id=...)`): unique_ids unchanged, so history, statistics and entity settings stay. Only rename an entry whose current entity_id is exactly the old one (respect user renames); skip if the new id is already taken and log a warning. New installs get the prefixed ids directly (suggested object ids / `has_entity_name` or explicit `entity_id`).
     2. Internal references in the integration (if any) use the new ids. No other behaviour change; names, states, attributes, options unchanged.
     3. CHANGELOG `### Dashboard notes`: the full old → new table above (renamed entities), "no new or removed entities".
     4. Tests for the migration (old id → new id; user-renamed id untouched; new id already taken → skipped).
     **No "Dashboard:" line on purpose:** Claude chat updates all dashboards, JS resources, automations and scripts itself right after the install. Do not change dashboards in this run.
   - Why: Consistent, recognisable entity IDs for all Smart KWL entities (the user asked for it explicitly).
   - Done when: v0.7.0 released and installed via Marketplace, HA restarted once, "Last release" says "Installed in HA (...): OK"; all 11 new entity IDs exist with plausible states, none of the old IDs exists any more; `sensor.smart_kwl_check_log` updates on every check; tests green.
