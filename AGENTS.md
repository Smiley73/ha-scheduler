# Contributor & AI Agent Guide — ha-scheduler

This repository is a **Home Assistant custom integration** (HACS category:
integration, domain `ha_scheduler`), not Home Assistant core. It provides
calendar entities whose all-day events are generated from schedule rules.

## What it does

Users define schedules per config entry ("scheduler"); each scheduler exposes
one calendar entity. Four schedule types, all stored in
`entry.options["services"]["default"]["schedules"]`:

- `date` — fixed month/day range, may wrap the year (Dec 15 → Jan 15)
- `week` — nth calendar week of a month, optionally bounded by weekdays;
  "first week" comes in `partial` and `full` variants; week starts depend on
  the schedule's `country_code` (Monday-first vs Sunday-first via Babel)
- `nth-day` — nth weekday of a month (occurrence 0-4, 4 = last) with
  `start_offset`/`end_offset` days
- `holiday` — resolved each year from the `holidays` library by
  country/category/name

## Layout

- `custom_components/ha_scheduler/`
  - `config_flow.py` — config + options flows (add/edit/remove/import
    holidays/default configuration)
  - `schedule_generator.py` — pure date math; `generate_schedule_dates()` is
    the single entry point; overlap validation uses a 400-year Gregorian
    cycle (lru_cached)
  - `holiday_importer.py` — `holidays`/Babel access, pattern analysis for
    imports, cache priming helpers
  - `calendar.py` — the `SchedulerCalendar` entity
  - `migrations.py` — config entry v1 (helper) → v2 (service) migration
- `pyproject.toml`, `uv.lock` — dependencies and their locked versions
- `scripts/sync_ha_constraints.py` — generates the `[tool.uv]
  constraint-dependencies` block from Home Assistant's
  `package_constraints.txt`
- `tests/` — pytest with `pytest-homeassistant-custom-component` (real
  `hass` fixture); shared fixtures in `tests/conftest.py`
  (`create_service_entry` builds a v2 entry)

## Dev setup and commands

```bash
uv sync --locked               # fresh clone or new worktree
./setup-dev.sh                 # once per clone: pre-commit hooks + smoke check
uv run pytest tests/ -q        # full suite
uv run ruff check custom_components/ scripts/ tests/ && uv run ruff format --check custom_components/ scripts/ tests/
uv run --locked python scripts/sync_ha_constraints.py --check
uv run mypy custom_components/ha_scheduler/
```

CI runs tests on Python 3.14 with a 95% coverage gate, ruff over
`custom_components/`, `scripts/` and `tests/`, the HA constraints check,
hassfest + HACS validation, CodeQL, and a weekly HA freshness check.
Dependencies are declared in `pyproject.toml` and `uv.lock` is committed. CI,
local setup and the pre-commit hooks all install the lock exactly, so a red
run means the commit or the environment changed. Upstream releases arrive as
Dependabot PRs that refresh `uv.lock` and are tested by CI before merge;
nothing tests newer releases between those PRs. Pre-commit runs from that same
locked environment.

## Conventions and gotchas

- **Event-loop discipline**: `holidays` and Babel do blocking I/O on first
  use. Never call them directly from async code — use
  `async_prime_holiday_cache()` / `hass.async_add_executor_job`. The
  calendar entity primes caches at setup, on options updates, and in a
  daily midnight refresh.
- **All-day events**: `CalendarEvent.end` is exclusive → stored end date
  + 1 day. `async_get_events` bounds are half-open per the HA calendar
  contract.
- **Entity naming**: `_attr_has_entity_name = True` with a `None` name for
  the default service so the entity takes the device name. Never define a
  member named `_async_update_listener` on the entity —
  `CalendarEntity` owns that name (HA 2026.6+) and shadowing it breaks
  dashboards; a resilience test guards this.
- **Schedule dicts**: every schedule carries a `uid` (backfilled from its
  storage key for schedules stored without one, e.g. migrated ones). Overlap checks exclude the edited
  schedule by uid.
- **Options writes**: use `_save_schedule`/`_remove_schedule` in the options
  flow (merge-on-write against a fresh read); do not write a stale snapshot.
- **Translations**: `strings.json` and `translations/en.json` must stay
  byte-for-byte identical. Selector option labels live under `selector` and
  are keyed by option *values*.
- **Options layout**: options live under `services`. v1 root-layout entries
  are converted by `migrations.py` before setup, so readers and writers
  handle only the services layout, with a plain `.get("services", {})`
  default. A layout change needs a migration, not reader fallbacks.
- **Versioning**: bump `manifest.json` version for every user-visible change;
  keep `SPEC.md` in sync. Config entry migrations live in `migrations.py`
  with `CURRENT_VERSION`/`CURRENT_MINOR_VERSION`.
- **HA constraints**: `uv.lock` must stay inside
  `homeassistant/package_constraints.txt` of the Home Assistant version phacc
  pins. The `constraint-dependencies` block in `pyproject.toml` is generated:
  never edit it by hand; after any lock change (a phacc bump especially) run
  `uv run --locked python scripts/sync_ha_constraints.py` and commit both
  files. CI and pre-commit run it with `--check`. Details in DEVELOPMENT.md.
- **Quality scale**: manifest claims `gold`; `quality_scale.yaml` tracks
  the honest per-rule status. Do not raise the claim without completing the
  rules.
