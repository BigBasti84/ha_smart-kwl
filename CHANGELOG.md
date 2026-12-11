# Changelog

## [0.7.0] - 2026-12-11 – Entity IDs with prefix smart_kwl_

### Changed
- Every entity of the integration now has an entity_id starting with `smart_kwl_`. On setup the existing entity registry entries of the 11 unprefixed entities are renamed (unique_ids unchanged, so history, statistics and entity settings stay). Only an entry whose entity_id is exactly the old default id is renamed; an entity the user renamed stays as it is. If the new id is already in use, the entity is not renamed and a warning is logged.
- New installs get the prefixed entity_ids directly. Names, states, attributes and options are unchanged; no change to the ventilation control.

### Added
- Unit tests for the migration (old id → new id, idempotent, user-renamed id untouched, taken new id skipped) and for the entity_ids of new installs.

### Dashboard notes
- Renamed entities (old → new); dashboards, automations and scripts that use the old ids must be updated:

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

- No new or removed entities. Entities that already had the prefix are unchanged.

## [0.6.3] - 2026-12-11 – Control rules as pure functions with unit tests

### Changed
- The control rules (base/away level, summer heat, humidity and CO2 demand, night mode, manual override expiry) moved from `SmartKwlController._compute_target` into the new module `rules.py` as pure functions without Home Assistant imports. The controller only reads the sensor states and calls them. Structure change only: same target levels, reasons, check log texts, `change_history`, entity IDs, states, attributes, options and stored data.

### Added
- Characterization tests that pin the 0.6.2 behaviour of the control rules through the controller (written and passing before the refactor) and unit tests per rule (missing/unavailable/invalid sensors, values exactly on a threshold, night window over midnight, override expiry); run in the Validate workflow.

### Dashboard notes
- No new, renamed or removed entities.

## [0.6.2] - 2026-12-11 – Debounce sensor events, write entities only on change

### Changed
- State changes of the humidity, CO2, away and summer-mode sensors are collected for 3 seconds (`SENSOR_DEBOUNCE_SECONDS`) and handled by one recalculation instead of one recalculation per sensor update. A reaction to a sensor change can therefore start up to 3 seconds later. Changes of the fan entity (control unit / manual change detection), the buttons, the number entities, the periodic check and the check after start are handled immediately as before. A running recalculation covers the collected events; a pending window is cancelled when the integration is stopped.
- Entities write their state only when the data they show has changed (status values, override state, filter values, fan on/off). An unchanged check no longer writes every entity again. `sensor.check_log` still updates on every check (its state contains the check time); the temperature mirror sensors still update from their source sensors.
- No change to the ventilation control: same target levels, manual and hardware override handling, night/away/summer rules, verification and retry.

### Added
- Unit tests for the controller (debounce, immediate fan events, hardware override detection, updates only on change); run in the Validate workflow.

### Dashboard notes
- No new, renamed or removed entities.
- `sensor.check_log` still changes its state on every check (re-render trigger). The other entities now get a new `last_updated` only when their value or attributes change.

## [0.6.1] - 2026-12-09 – Fix sensor load error

### Fixed
- `sensor.target_fan_level`, `sensor.smart_kwl_manual_override_until` and `sensor.smart_kwl_filter_last_cleaned` failed to load in 0.6.0 (`AttributeError: 'SmartKwlStatusSensor' object has no attribute '_attr_state_class'` while restoring the last state). Status sensors without a state class now restore their last state normally.
- Entities register their controller listener only after they were set up successfully, and ignore controller updates while they are not added (no more `RuntimeError: Attribute hass is None` after a failed entity setup). Applies to all sensor, binary sensor, number and button entities.

### Added
- Unit tests that create, add, update and remove every entity class (also without optional attributes); run in the Validate workflow.

### Dashboard notes
- No new, renamed or removed entities.

## [0.6.0] - 2026-12-09 – Cleanup per code review decisions

### Changed
- A fan level change on the physical control unit now starts the same timed manual override as the dashboard button: fixed level, duration from the option "Override duration after a fan level change on the control unit" (`manual_increase_hold_hours`, default 2 h), survives HA restarts, cancel button returns to automatic. Increase and decrease behave the same (before: the level was only a floor). A new press replaces an active override.
- Own fan writes are recognised by their `Context`; recalculations are serialized and coalesced (no overlapping writes to the unit).
- Config is parsed once per setup.
- Temperature mirror sensors update immediately when their source changes.
- `sensor.check_log` state is now `<check timestamp> | <action line>` and changes on every check.
- Filter "last cleaned" is stored timezone-aware (stored value is migrated).
- New option "Debug: keep detailed check log" (default off).

### Removed
- Entities (see Dashboard notes), the bundled `dashboard/*.yaml` files and `www/smart_kwl_diagram.svg`, the option `filter_lifetime_entity` and the Vallox service-counter tracking, the unused external increase/decrease hold logic.

### Dashboard notes
- Removed `sensor.target_fan_percentage` – use `sensor.target_fan_level`.
- Removed `sensor.humidity_low`, `sensor.humidity_high`, `sensor.co2_low`, `sensor.co2_high` – no replacement.
- Removed `sensor.smart_kwl_filter_days_remaining`, `sensor.smart_kwl_filter_months_remaining`, `sensor.smart_kwl_filter_cleaning_status`, `sensor.smart_kwl_filter_lifetime_source` – use `sensor.smart_kwl_filter_days_since_cleaning`.
- Removed `sensor.smart_kwl_manual_override_level` – use `number.smart_kwl_manual_override_level` (pending level) or `binary_sensor.smart_kwl_manual_override_active`.
- Removed `sensor.smart_kwl_external_manual_hold` – hardware changes now show as `binary_sensor.smart_kwl_manual_override_active` = on.
- Removed `fan.manual_fan_level` – use the manual override number/button entities.
- `sensor.check_log`: removed attributes `target_level`, `default_level`, `base_level`, `summer_heat_active`; `last_check_lines` and `check_history` only exist when the debug option is on. Kept `last_reason` and `change_history`; `change_history` now has at most 5 entries with only the fields `at`, `before_level`, `after_level`, `reason` (removed `status`, `sensor_value`, `sensor_threshold`). The state format changed to `<timestamp> | <action line>` and changes on every check.
- `sensor.check_log` attribute `last_reason`: `manual_hardware_override_floor`, `manual_external_increase_hold` and `manual_external_decrease_hold` no longer occur; a hardware change shows `manual_override`.
- Added device/state classes: `sensor.humidity_combined` (humidity), `sensor.co2_combined` (CO2), `sensor.incoming_temperature`, `sensor.outgoing_temperature`, `sensor.outside_temperature`, `sensor.exhaust_temperature` (temperature), `sensor.smart_kwl_filter_days_since_cleaning` (duration, d); all measurement. States and units unchanged.
- Removed bundled dashboard YAML files `dashboard/smart_kwl_checks_card.yaml`, `dashboard/smart_kwl_mushroom_dashboard*.yaml`.

## [0.5.2] - 2026-12-09 – Process test release

### Changed
- Process test release, no functional changes.

### Dashboard notes
- No new, renamed or removed entities.

## [0.5.1] - 2026-12-09 – Process test release

### Changed
- Process test release, no functional changes.

### Dashboard notes
- No new, renamed or removed entities.

## [0.5.0] - 2026-12-09 – Marker release: maintenance via Claude Code

### Changed
- Maintenance of ha_smart-kwl is now done through Claude Code; this release marks that switch. No functional changes to the integration.
- CI: HACS validation and hassfest run on every push to `main`; GitHub releases are created by a tag-based release workflow that is gated on both validations.
- Added MIT license.
- Added `HANDOFF.md` for the hand-off between code releases and Home Assistant installs/dashboards.
- Every release now requires a `### Dashboard notes` section in the CHANGELOG.

### Dashboard notes
- No new, renamed or removed entities.

## [0.2.2] - 2026-05-22
### Fixed
- Added summer-heat base-speed handling: when outside air is hotter than incoming air by the configured delta, the controller lowers the default fan base level to the configured summer heat level.
- Preserved humidity and CO2 priority above the base level while suppressing false sensor reasons when the computed target remains at the configured default speed.
- Dashboard flow chart and recent changes now only show a reason when the fan target differs from the configured default speed.

## [0.2.1] - 2026-05-19
### Fixed
- Replaced non-thread-safe task scheduling paths in the controller (`hass.async_create_task` from non-loop context) with thread-safe job scheduling to avoid Home Assistant runtime warnings and un-awaited coroutine side effects.
- Added target-entity readiness guard to defer fan/climate writes until startup state is valid, reducing transient `fan_mode None` and failed verification warnings.
- Reduced startup warning noise for optional away/summer sensors by treating temporary unavailable states as non-fatal during initialization.
- Dashboard v3 temperature bubbles now display integer values (rounded) instead of one decimal place.
- Dashboard v3 mobile action buttons now use stable MDI icons/text for Start/Cancel and hardened state-safe styling so they match desktop rendering on iOS.

## [0.2.0] - 2026-05-19
### Added
- Enhanced temperature flow card with fan-speed reason text and explicit summer/night mode status labels.
- Change-history events now persist source sensor value/threshold context for humidity and CO2 decisions.

### Changed
- Filter Status card redesigned with full-width progress bars, day-based labels, and improved button alignment.
- Filter cleaning logic now disables/greys out cleaning actions when filter replacement is due before next cleaning.
- Fan speed mini-graph now renders sharp transitions (`smooth: false`) so short spikes are visible.
- Overview layout updated so Recent Changes is shown as the final section beneath Manual Override.

## [0.1.29] - 2026-05-17
### Fixed
- Hardware manual fan changes are now handled as timed hardware overrides (default 2h via manual override default), including proper activation state and cancel behavior.
- Hardware override now behaves as a floor: automation can increase fan speed when needed, but will not reduce below the hardware-selected level during the active hold.
- Manual Override control availability now consistently follows `manual_override_active`, preventing stale/unexpected disabled states in Start/selector controls.

### Changed
- Manual Override dashboard layout updated so Fan Speed and Duration selectors use identical 8-column grids for uniform button widths.
- Manual Override heading style adjusted for better visual consistency with surrounding cards.

## [0.1.28] - 2026-05-16
### Fixed
- **Controller race condition**: `_last_commanded_level` and `_last_apply` are now set *before* `await _apply_fan_level_with_verification()` in all three apply paths. Previously the fan state-change event fired during the internal 1 s sleep before the guard fields were written, causing every automation write to be misclassified as a hardware manual change.
- **False `manual_hardware_decrease/increase` history entries**: Added a second guard — any fan level that matches `_last_commanded_level` is always treated as a controller-applied change (regardless of timing). Widened the time-window guard from 15 s to 30 s as additional safety.
- **Start button always grey**: Root cause was the false hardware detections setting `external_manual_hold`, which made the Apply button entity unavailable. Eliminated by the race-condition fix above.
- **Dashboard**: All enable/disable logic now uses `binary_sensor.smart_kwl_manual_override_active` as the single source of truth. No more dependency on entity availability or `external_manual_hold` for visual state.
- **Dashboard v3**: Added `smart_kwl_mushroom_dashboard_v3.yaml` with all current fixes applied.
### Changed
- Selector rows (`horizontal-stack`) now correctly block interaction while an override is active and re-enable immediately after cancel.
- Start button shown in green when available, grey when blocked.
- Cancel button shown in red when an override is active, grey/blocked otherwise.

## [0.1.27] - 2026-05-14
### Changed
- Manual Override card now displays graphical radio-button tiles for fan speed and duration selection
- Speed: 4×2 grid of tiles (1–8), selected tile highlighted in blue with blue border
- Duration: 4×2 grid of tiles (1h–8h), selected tile highlighted in green with green border
- All controls dimmed when an override is active (read-only visual feedback)
- **Requires**: `button-card` custom card from HACS (Frontend)

## [0.1.26] - 2026-05-14
### Fixed
- Manual override state now persists across HA restarts and integration reloads
- Active override (level + expiry time) is saved to HA storage on apply and restored on startup
- If the override expired while HA was offline, it is discarded on restore rather than resumed
- Override storage is cleared on cancel or natural expiry

## [0.1.25] - 2026-05-14
### Fixed
- Manual Override card fully rewritten using native HA card types only (no `custom:button-card` required)
- Fan Speed and Duration use standard number sliders; Start/Cancel use native `type: button` entity cards
- Progress bar rendered as a Unicode block-character bar inside a `conditional` + `markdown` card using Jinja2 templates

## [0.1.24] - 2026-05-14
### Fixed
- Manual Override card: removed `button_card_templates` and `variables` — `service_data.value` does not support JS template syntax in button-card; each button now hardcodes its own value directly, fixing "Configuration error" on all selector tiles

## [0.1.23] - 2026-05-14
### Changed
- Manual Override dashboard card redesigned with graphical controls:
  - Fan speed selector: 8 clickable radio-button tiles (1–8), highlighted in blue when selected
  - Duration selector: 8 clickable radio-button tiles (1h–8h), highlighted in green when selected
  - Start / Cancel action buttons with live conditional styling (green/active vs greyed-out)
  - Animated progress bar with remaining-time countdown when a timed override is active
  - All controls are visually dimmed when any override (timed or hardware) is active
- Requires `custom:button-card` (HACS) for the new card to render correctly

## [0.1.22] - 2026-05-14
### Fixed
- Diagnostic and filter sensors now restore and retain last valid values across restarts/unavailable source periods to reduce `Unknown` states
- Dashboard now uses explicit per-entity names so labels stay clean without `Smart KWL` prefix regardless of entity registry caching

## [0.1.21] - 2026-05-14
### Changed
- Reduced README/HACS logo display size for cleaner integration details page
- Re-enabled manual override level and duration controls on the dashboard
- Removed redundant "Smart KWL" label prefix from entity names in dashboard cards
- Filter lifetime source now falls back to `sensor.vallox_rs485_ventilation_ventilation_service_counter` if not explicitly configured
- `Filter Last Cleaned` is now formatted as `DD-MM-YYYY`

## [0.1.20] - 2026-05-14
### Fixed
- External hardware fan-level changes are now written to `change_history` and visible in Recent Changes
- Added delayed post-start verification pass after HA restart/integration reload to recheck and enforce expected fan speed once entities settle

## [0.1.19] - 2026-05-14
### Fixed
- Control loop now enforces fan speed when observed level differs from computed target, even inside check interval
- `unchanged` and `skipped_interval` paths now require actual level to already match target
- Improved tracking of last applied level using verified observed level after writes
- Added `sync_check` trace lines in check details for expected vs observed mismatch diagnostics

## [0.1.18] - 2026-05-13
### Changed
- Filter lifetime now derives from a configured sensor entity (`filter_lifetime_entity`) that reports months remaining
- Removed fixed/manual lifetime date logic from setup and runtime calculations
- Setup/options now require selecting a filter lifetime sensor (default: `sensor.vallox_rs485_ventilation_ventilation_service_counter`)

### Dashboard
- Replaced filter install date row with `sensor.smart_kwl_filter_months_remaining`

## [0.1.17] - 2026-05-13
### Added
- New setup/options field `filter_install_date` so filter install/change date is set explicitly during first integration setup

### Changed
- Filter lifetime is now capped at a strict maximum of 365 days (1 year)

### Fixed
- `Recent Changes (Last 5)` now records manual override apply/cancel actions even when fan level remains unchanged
- Filter store initialization now prefers configured install date when creating first-time filter metadata

## [0.1.16] - 2026-05-13
### Fixed
- Corrected release packaging so `button.smart_kwl_cancel_manual_override` is included in the published tag

## [0.1.15] - 2026-05-13
### Changed
- Removed `number` entity controls (level and duration steppers) from dashboard Manual Override card
- Added Cancel Manual Override button to dashboard
- Added combined Fan/Humidity/CO2 history graph to dashboard

## [0.1.14] - 2026-05-13
### Added
- External manual fan change handling:
	- Manual decrease is held until a new automation event occurs
	- Manual increase is held for a configurable duration and can be exceeded by higher event-driven demand
- New integration settings:
	- `manual_increase_hold_hours`
	- `manual_override_default_hours`
- Timed manual override controls:
	- `number.smart_kwl_manual_override_level`
	- `number.smart_kwl_manual_override_duration`
	- `button.smart_kwl_apply_manual_override`
	- `binary_sensor.smart_kwl_manual_override_active`
- Extended check-log attributes with `change_history` for reliable dashboard rendering of recent level transitions

### Changed
- Dashboard updated with a dedicated Manual Override section and status entities
- Recent changes card now reads level transitions from `change_history` instead of short check-run parsing

## [0.1.13] - 2026-05-13
### Fixed
- Removed problematic static path registration in `__init__.py` that caused setup failure
- Replaced picture-elements diagram card with markdown flow diagram (simpler, no image URL issues)
- Dashboard now stable and loads correctly

## [0.1.12] - 2026-05-13
### Added
- Filter maintenance tracking: days since last cleaning, remaining lifetime, cleaning status (ok/due_soon/overdue)
- `button.smart_kwl_filters_cleaned` — press to record a filter cleaning event
- Filter data persisted via HA storage (survives restarts)
- Ventilation diagram card (`picture-elements`) with temperature overlays on all 4 air paths
- Filter status shown as color-coded icon (green/amber/red) on the diagram
- Full filter status dashboard card with last-cleaned date and install date
- SVG diagram served automatically from integration `www/` folder at `/local/smart_kwl_diagram.svg`

## [0.1.11] - 2026-05-13
### Fixed
- Ventilation On binary sensor now correctly shows On for climate entities (state is `heat`/`auto`, not `on`)
- Dashboard rewritten with direct entity IDs — no more loop-based discovery that silently failed
- Dashboard simplified: fewer template loops, cleaner cards

## [0.1.10] - 2026-05-13
### Fixed
- Added `device_info` to all entity classes (sensor, binary_sensor, fan) — required for `_attr_has_entity_name = True` in HA 2024.x+; without this, no entities were registered
- Removed Diagnostics card from dashboard
- Improved temperature history graph (all 4 temperature sensors)

## [0.1.9] - 2026-05-13
### Fixed
- Fixed `AttributeError: property 'config_entry' has no setter` when opening integration options in HA 2024.x+

## [0.1.8] - 2026-05-13
### Fixed
- Fixed thread-safety issue in controller state-change scheduling that caused `coroutine was never awaited` warnings and instability
- Updated manifest documentation and issue tracker URLs to the actual repository

## [0.1.6] - 2026-05-13
### Added
- New Mushroom dashboard template at dashboard/smart_kwl_mushroom_dashboard.yaml
- New combined diagnostic sensors for CO2 and humidity including low/high thresholds
- New binary sensors for Summer Mode Active and Night Mode Active

## [0.1.5] - 2026-05-13
### Fixed
- Check log now always reports summer mode state via `summer_check` line
- Night decision logging now clearly shows when `night_summer` is applied

## [0.1.4] - 2026-05-13
### Fixed
- Dashboard card now auto-detects Smart KWL check log sensor entity ID instead of relying on a single hardcoded ID

## [0.1.3] - 2026-05-13
### Added
- Added Smart KWL integration icon at assets/smart_kwl_icon.svg

## [0.1.2] - 2026-05-13
### Changed
- Added explicit optional toggle for home/away mode in config flow
- Enforced validation: night max fan level must be higher than night summer fan level
- Updated defaults: night max fan level 5, night summer fan level 4
- Added controller fallbacks with warning logs when required entities are unavailable or invalid

## [0.1.1] - 2026-05-13
### Added
- Dedicated Smart KWL manual fan entity with discrete levels 1..8
- Support for climate target entities using fan_mode level mapping

### Changed
- Config flow fan level fields now use discrete 1..8 input constraints
- Improved config flow descriptions for optional fields and temperature mapping
- Threshold steps for humidity/CO2 now focus on min/max value entry only

## [0.1.0] - 2026-05-13
### Added
- Initial release for HACS custom integration
- Multi-sensor support (humidity, CO2)
- Configurable thresholds and modes
- Dashboard card and diagnostics
