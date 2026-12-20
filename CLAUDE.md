# 🔨 Shared-Bot-Utilities

Code shared by AluBot, IreBot and Dota2Bot: the distribution is `shared-bot-utilities`, and it imports as `shared`.
It isn't on PyPI: each bot installs it, editable, from this checkout next to its own folder (`../Shared-Bot-Utilities`).
The map of modules is in [README.md](README.md); the scheduler is explained in [docs/scheduler.md](docs/scheduler.md).

## 🛠️ Commands

- `uv run ruff check`, `uv run ruff format --check`, `uv run ty check` and `uv run pytest`, the same as CI
  (`.github/workflows/tests.yml`). Run all of them before committing.
- The database tests (pool, migrations, scheduler, sqlcheck) need PostgreSQL in `SHARED_TEST_POSTGRES`; in dev, LalaBot's `dev-db` works
  (`postgresql://postgres:<password>@localhost:5433/postgres`). Without it they're skipped.
- `ruff` and `ty` are pinned to the bots' versions in `pyproject.toml`: bump them together with the bots.

## 🔗 Changing it means changing the bots

- Every change ships to three bots. Before renaming or removing anything, search `../AluBot`, `../IreBot` and
  `../Dota2Bot` for its uses, and run their checks too.
- The bots' CI clones this repo's `main` from GitHub, so push here first, then the bot change that needs it.
- `shared.apis.dota2bot` is the contract between Dota2Bot's API and IreBot: change both sides together.

## 📐 Conventions

- Commits use [gitmoji](https://gitmoji.dev/): a Unicode emoji, then a short imperative summary,
  e.g. `✨ Add ExpiringCache.pop`, `🐛 Fix eow in timeparse on Sundays`.
- Every public module, class and function has a numpy-style docstring: there's no docs site, editors show them.
- Logging is loguru with `{}` placeholders, not `%s`.
- Silence a ruff rule by name, not by code: `# ruff: ignore[blind-except]`, not `# noqa: BLE001`.
- Say "dev" (the dev machine) and "prod" (the VPS, `BOT_ENV=prod`). Don't write "at home".
