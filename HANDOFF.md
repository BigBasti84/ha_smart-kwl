# Handoff

Shared between Claude Code (code changes and releases) and Claude Cowork (installs updates, maintains dashboards).

## Last release

- Integration: Smart KWL (`smart_kwl`)
- Version: v0.7.0
- Released: 2026-12-11
- Changes and entity changes: `CHANGELOG.md` → `## [0.7.0]` → "Dashboard notes"
- Home Assistant update entity: `update.smart_kwl_update`
- Installed in HA (2026-12-11 23:46): OK – installed_version v0.7.0, one restart (23:43, HA back 23:44:04, integration loaded 23:44:16). Release and Validate workflows green (73 tests; Release run https://github.com/BigBasti84/ha_smart-kwl/actions/runs/48891305661). Migration: all 11 entities renamed, all 20 entities of the config entry now `smart_kwl_`-prefixed; none of the 11 old ids exists any more (404). States same as before the restart: `sensor.smart_kwl_target_fan_level` 2, `sensor.smart_kwl_humidity_combined` 33.44, `sensor.smart_kwl_co2_combined` 666.0, temperatures incoming/outgoing/outside/exhaust 18.0/22.0/5.0/6.0, `binary_sensor.smart_kwl_ventilation_on` on, `_summer_mode_active` off, `_night_mode_active` off. `sensor.smart_kwl_check_log` updates on every check (23:44:32 → 23:46:10, `idle_base_default`); fan_mode 2 = target 2. No errors from smart_kwl; only the usual startup warnings (`sensor.weather_station_kohlendioxid`, `climate.vallox_rs485_ventilation_ventilation` not loaded yet). **Open for Claude chat:** dashboards, JS resources, automations and scripts still have to be switched to the new ids (not done in this run, as requested).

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

Older entries: `HANDOFF-archive.md`.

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

12. **2026-12-12: Token-saving rules in CLAUDE.md, archive old Done entries (no release)** — Done 2026-12-12, no release (on `main`, no tag, no version bump, no HACS install, no HA restart). `CLAUDE.md` has a new "Token usage" section (19 lines). Done entries 1–9 moved unchanged to `HANDOFF-archive.md`; "Done" keeps the newest 3 entries (this one included). New size of `HANDOFF.md`: 9526 bytes.
