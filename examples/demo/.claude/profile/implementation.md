# Profile of /wh:implementation

Illustrative example: the demo has no code; the commands below only show the format of each section. In a real repo, each line comes from a source in the repo.

## Commands
build: `make build` [inferred]
suite: `make test` [inferred]
typecheck: `make lint` [inferred]
service: `PORT=<port> DB_NAME=demo-<slug>-<port> make run` [inferred]
health: `curl -sf localhost:<port>/health` [inferred]

## Build
`make build` (no new warning = green; verdict by the exit). [inferred]

## Tests
Area: `make test FILTER=<filter>`. [inferred]
Suite: `make test` (verdict by the exit; to read: `make test 2>&1 | tail -30`). [inferred]
Acceptance of an item = the area test that only goes green with the item done; a new test when there is none.

## Checks
`make lint` (end of lane and final QA). [inferred]

## Disposable service
`PORT=<port> DB_NAME=demo-<slug>-<port> make run 2>&1 | tail -5`; ready when `curl -s localhost:<port>/health` answers `ok`; stop: `kill <pid>`. [inferred]

## Contract
DTOs in `src/*/dto`, HTTP routes and the persisted format of the rental. Fixture: snapshots in `tests/__snapshots__`, updated with `UPDATE_SNAPSHOTS=1 make test` and reviewed through `git diff tests/__snapshots__`. [inferred]

## Union files
`src/shared/error_codes` `src/shared/messages` (append only). [inferred]

## Protected files
`CHANGELOG.md`, `docs/features/*`, `docs/GLOSSARY.md`, `.claude/profile/*`, `docs/reports/*`.

## Enricher reading
Always: `docs/features/README.md` and `docs/GLOSSARY.md`. When the task touches the area: the feature's file. Before any grep: `codegraph explore`.

## Visual or e2e QA
—

## Closing docs
Changelog: `CHANGELOG.md`. Feature map: `/wh:feature-docs`. Glossary: `docs/GLOSSARY.md`. Open items: —. Conventions: —.

## Report
`docs/reports/<date>-<slug>.md`

## Models
—

## Worktree commands
—
