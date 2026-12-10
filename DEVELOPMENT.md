# Development Guide

Setup, tests and CI for contributors. For installing and using the integration,
see the [README](README.md); agents also read [AGENTS.md](AGENTS.md).

## Setup

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git.
uv fetches the Python version pinned in `.python-version` (3.14) itself.

```bash
git clone https://github.com/Smiley73/ha-scheduler.git
cd ha-scheduler
uv sync --locked
./setup-dev.sh
```

`uv sync --locked` creates `.venv` with exactly the versions in `uv.lock`. The
script syncs the same way, installs the pre-commit hooks (from the main
checkout only) and runs ruff and the tests once. The hooks are shared by every
worktree, so a new worktree needs only `uv sync --locked`.

## Tests and lint

`uv run` re-syncs `.venv` before running, so no activation is needed.

```bash
uv run pytest tests/ -q          # add a path or ::test_name to narrow it
uv run pytest tests/ --cov=custom_components/ha_scheduler --cov-report=term-missing --cov-fail-under=95
uv run ruff check custom_components/ scripts/ tests/ && uv run ruff format --check custom_components/ scripts/ tests/
uv run mypy custom_components/ha_scheduler/
uv run pre-commit run --all-files
```

The coverage command mirrors the CI gate. Use `uv run pytest tests/ -s` with
`breakpoint()` to debug a test.

## Pre-commit

Every commit runs the hooks in `.pre-commit-config.yaml`: ruff check (with
`--fix`), ruff format, mypy, the test suite, the Home Assistant constraints
check (when `pyproject.toml` or `uv.lock` change), and the whitespace,
end-of-file, YAML, large-file and merge-conflict checks. Hooks fix what they can; stage the
fixes and commit again. `git commit --no-verify` skips them, but CI will not.

The ruff, mypy and pytest hooks run through `uv run --locked` against
`uv.lock` from any checkout or worktree, with no venv to activate. They fail
if `pyproject.toml` and `uv.lock` disagree.

`pre-commit autoupdate` does not manage ruff, mypy or pytest; their versions
come from `uv.lock`. To change a dependency, edit `pyproject.toml` (or use
`uv add` / `uv lock --upgrade-package <name>`), run `uv lock`, and commit both
files. Dependabot opens PRs that refresh `uv.lock`.

## Home Assistant version and constraints

The tested Home Assistant version is the one
`pytest-homeassistant-custom-component` (phacc) pins exactly; the
`homeassistant>=` floor in `pyproject.toml` is only the oldest supported
release. uv resolves against Home Assistant's package metadata but not against
its `homeassistant/package_constraints.txt`, so without help indirect packages
drift above what a real Home Assistant install ships.

`scripts/sync_ha_constraints.py` closes that gap. It reads the constraints file
from the installed `homeassistant` package (the version in `uv.lock`) and writes
a generated `[tool.uv] constraint-dependencies` block in `pyproject.toml`. The
block holds only entries for packages in the lock that neither Home Assistant
nor phacc pin exactly themselves: those pins are enforced already, and
repeating them would make every phacc bump unresolvable. Never edit the block
by hand.

```bash
uv run --locked python scripts/sync_ha_constraints.py            # regenerate the block, re-lock
uv run --locked python scripts/sync_ha_constraints.py --check    # what CI and pre-commit run
uv run --locked python scripts/sync_ha_constraints.py --bump     # move phacc to the latest release (or --bump VERSION)
```

`--check` fails when the block is stale or when any locked package falls
outside Home Assistant's full, unfiltered constraints file. A conflict with a
package Home Assistant or phacc pin themselves is only a warning: only
upstream can fix it.

**When Dependabot bumps phacc**, its PR (group `home-assistant`) fails the
Lint workflow's ha-constraints hook whenever the block has to change. Check out
the branch, run the regenerate command above, and push `pyproject.toml` and
`uv.lock`. Dependabot stops rebasing a PR once someone else has pushed to it;
use `@dependabot recreate` and repeat if it needs a rebase.

**If no phacc PR arrives**, Dependabot probably could not resolve the bump
(it opens no PR then). The weekly HA freshness workflow fails when a newer
phacc has been released for more than 14 days. Run `--bump VERSION` on a new
branch, check the result, and open the PR yourself.

Security updates for packages the block or Home Assistant constrain cannot
resolve either, so their alerts stay open until Home Assistant moves. That is
intended: the tests run on the package set a real install has.

`packaging` is used by the script but is not a direct dev dependency; it comes
from Home Assistant. Adding it to the dev group would also make Dependabot
rewrite the identical `packaging>=` entry in the generated block.

## Running Home Assistant locally

Use a separate venv so Home Assistant's dependencies stay out of the test venv,
and symlink the integration into its config directory:

```bash
mkdir -p ~/ha-dev/config/custom_components && cd ~/ha-dev
uv venv && source .venv/bin/activate
uv pip install homeassistant
ln -s /path/to/ha-scheduler/custom_components/ha_scheduler config/custom_components/ha_scheduler
hass -c config --debug
```

Open `http://localhost:8123`, then add the integration as described in the
[README](README.md#initial-setup). Restart Home Assistant after
changing the integration. For an existing installation, symlink
`custom_components/ha_scheduler` into its `custom_components` directory the
same way.

Debug logging is described under
[Troubleshooting](README.md#-troubleshooting) in the README.

## Continuous integration

GitHub Actions:

- **Test**: pytest with the 95% coverage gate. Installs with `uv sync --locked`
  and runs on push, pull request and manual dispatch, with no scheduled run.
- **Lint**: ruff, mypy, the Home Assistant constraints check and the repo
  hygiene pre-commit hooks. Installs with
  `uv sync --locked` and runs on push and pull request, with no scheduled run.
- **Validate**: HACS and hassfest. Runs on push, pull request, manual dispatch
  and daily.
- **HA freshness**: fails when a newer phacc has been on PyPI for more than 14
  days without reaching `uv.lock`. Runs weekly and on manual dispatch.
- **CodeQL**: security analysis. Runs on push, pull request and weekly.

## Code style

- Home Assistant's coding standards, formatted and linted by ruff
- Type hints required
- American English for all text
- Test coverage at or above the 95% CI gate
