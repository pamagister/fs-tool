# Web UI

fs-tool ships a local, dependency-free web interface that exposes the CLI
generically. It is served from the same process with the standard library
(`http.server`) and binds to the loopback interface by default.

## Start the UI

```bash
fs-tool gui
# or the dedicated console script
fs-tool-gui
# or run the module directly
python -m fs_tool.web
```

Options:

- `--host` (default `127.0.0.1`) — interface to bind.
- `--port` (default `8765`) — port to listen on.
- `--open-browser/--no-open-browser` — open the default browser on start.

The server is local-only by default. Do not expose it to untrusted networks.

## Global settings

The top bar holds settings that apply to every command:

- **Allowed roots** and **Write roots** — persisted to the fs-tool configuration
  file (`config.toml`). Write roots must lie within allowed roots.
- **Manipulate originals** — persisted `allow_manipulate_originals` flag.
- **Default path** — a convenience value used to pre-fill path arguments; stored
  in the browser only.
- **Format** and **verbose** — output format and verbosity; stored in the browser.

Choose **Save config** to persist the roots and originals flag. The configuration
file is the same one used by the CLI, so changes apply to both.

## Commands and parameters

The left sidebar lists every CLI command, grouped by command group (`inspect`,
`verify`, `write`, `photosort`, and the top-level commands). Selecting a command
renders its parameters automatically from the live CLI definition — the form is
generated from the Typer/Click command tree, so it stays in sync as the CLI
grows. No per-command form is maintained by hand.

Parameter kinds are derived automatically:

- flags render as checkboxes,
- repeatable options render as add/remove lists,
- numeric options render as number inputs with bounds,
- path arguments render with a **Browse** button (server-side directory browser
  restricted to allowed roots).

## Run and results

Press **Run** to execute the command through the real CLI code path. The UI
shows:

- the exact `argv` that was executed,
- the process exit code and `success` / `complete` badges,
- `errors` and `warnings` sections,
- a collapsible view of the JSON envelope result.

Filesystem paths in the result are rendered as clickable `file://` links.

## Write operations and safety

Write commands (`write.*` and `photosort apply`) default to a **dry run** and
never modify the filesystem unless you uncheck **Dry run** and confirm the
execution dialog. The safety model is never bypassed: allowed roots, write roots,
originals protection, symlink refusal and no-overwrite guarantees all still
apply because the command runs through the normal CLI path.

## API

The UI is a thin client over a small JSON API:

- `GET /api/schema` — generic command/parameter schema.
- `GET /api/config` / `POST /api/config` — read and update configuration.
- `POST /api/run` — execute a command, returning `argv`, `exit_code`, `envelope`,
  `stdout` and `stderr`.
- `GET /api/browse?path=<dir>` — allowed-root-restricted directory listing.