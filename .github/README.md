# 🔨 Shared-Bot-Utilities

[![Tests](https://github.com/Aluerie/Shared-Bot-Utilities/actions/workflows/tests.yml/badge.svg)](https://github.com/Aluerie/Shared-Bot-Utilities/actions/workflows/tests.yml)

Shared utilities, concepts and small API wrappers for my bots.

At some point I realized that the `utils` folders in [@Aluerie/AluBot](<https://github.com/Aluerie/AluBot>) and [@Aluerie/IrenesBot](<https://github.com/Aluerie/IrenesBot>) held "same but different" files. So, in the spirit of DRY (don't repeat yourself), I moved them into this repository, and my bots now install it as a package.

> [!NOTE]
> This is not on PyPI. The bots install it from a checkout of this repository that sits next to them.

## What's inside

| Module | What it does |
| --- | --- |
| `errors` | The exception hierarchy and the `Policy` that tells error handlers whether to respond to the user and/or notify developers. |
| `concepts` | Building blocks for the bots: `BotBase`, the error notification manager, `LogNotifier` (warnings and logged errors to the notifications channel), a `tasks.loop` subclass with error notifications, logging setup, the database pool (`concepts.db.Pool`, asyncpg's with the typed `fetch_as` & co. methods), and `migrations`: numbered SQL files in a bot's `migrations/` folder, applied once each, in order, when the bot starts. |
| `apis` | Small async clients: Steam Web API, dota2.com datafeed, OpenDota, Stratz, 7TV, speedrun.com, and the local API of my Dota2Bot. |
| `typings` | `TypedDict` schemas of those APIs' responses. |
| `models` | Typed data validated at runtime with pydantic: `@db_row` and `@api_model` dataclasses, and `parse_json` for API responses. The pool's `fetch_as`/`fetchrow_as`/`fetchcol_as`/`fetchval_as` methods read query results into them (or into plain types). |
| `cache` | `@cache` for async functions (LRU, timed or unlimited) and `ExpiringCache`. |
| `clock` | Datetime helpers: human-readable time differences and Discord timestamps. |
| `fmt` | Text formatting: codeblocks, plurals, ordinals, pretty-printed mappings for embeds. |
| `fuzzy` | Fuzzy string matching, based on RoboDanny's. |
| `scheduler` | Persistent jobs (reminders, birthdays, periodic messages) in a PostgreSQL table, which it creates itself: times on the clocks of a timezone, RRULE repeats, retries, skipping occurrences that are too late, at-least-once delivery across restarts. How it all works: [docs/scheduler.md](../docs/scheduler.md). |
| `gh` | Git helpers: latest commits with gitmoji titles, line counting. |
| `translate` | Google Translate. |
| `globs` | Global constants: user agent, emotes, logos, colours. |
| `timeparse` | Times that users type in ("2h30m", "tomorrow 3pm", "eow", ISO, Discord timestamps), understood in their timezone, and splitting a time from the text of a chat message. |
| `sqlcheck` | For tests: finds the SQL string literals in a bot's source and prepares each one in a throwaway database built from the bot's migrations, so a wrong table or column fails CI instead of prod. |
| `runtime` | Running under a supervisor (systemd now, Docker later): `is_prod` (`BOT_ENV=prod`) to tell prod from a run at home, `notify_ready` (systemd's `READY=1` and Docker's health file), `watchdog_loop` (systemd's watchdog, the health file, and a thread that ends a frozen process after dumping its stacks), and `run_until_sigterm` for a clean shutdown on `systemctl stop` / `docker stop`. |
| `ut` | Everything else: the `MISSING` sentinel, `measure_time`, `run` (uvloop on Linux). |

## Using it in a bot

The package is `shared-bot-utilities`, and the code imports itself as `shared` (e.g. `from shared import errors`).
Each bot installs it, editable, from a checkout of this repository next to the bot's own folder:

```text
CODE/
├── AluBot/
├── Dota2Bot/
├── IreBot/
└── Shared-Bot-Utilities/   <- this repository
```

```toml
# the bot's pyproject.toml
[project]
dependencies = ["shared-bot-utilities", ...]

[tool.uv.sources]
shared-bot-utilities = { path = "../Shared-Bot-Utilities", editable = true }
```

So an edit here shows up in every bot right away, without any version bumps. The other side of that: every bot runs whatever this checkout has, so push changes here before pushing a bot that needs them. The bots' CI and VPS deploys clone or pull this repository next to the bot before `uv sync`.

### Dependencies and tooling

* The runtime dependencies are in [`pyproject.toml`](../pyproject.toml), and the bots get them by installing the package. Only `[tool.uv.sources]` entries (like the `steamio` fork) don't carry over: uv reads sources from the project it syncs, so each bot has to repeat them.
* After changing the dependencies here, run `uv lock` in each bot, because their `uv.lock` records them.
* This repository has its own ruff, ty and pytest config, and its CI runs all three. Its ruff and ty versions are pinned to the bots' versions.

## License

[MPL-2.0](LICENSE). Some modules are adapted from other MPL-licensed projects (mostly [RoboDanny](https://github.com/Rapptz/RoboDanny)); each of those files says where its code comes from.
