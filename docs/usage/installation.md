# Installation

This page gets fs-tool running on a **completely blank** computer — a fresh
Windows or Linux machine where **nothing** is installed yet: no Python, no uv,
no terminal tricks. You only need to copy and paste a few commands.

fs-tool is a normal Python package published on
[PyPI](https://pypi.org/project/fs-tool-cli/). The same commands work on
Windows, macOS and Linux. Windows is fully supported.

The recommended route uses [uv](https://docs.astral.sh/uv/). It is a single
small program that installs fs-tool **and** downloads a matching Python
automatically — so you do **not** need to install Python yourself.

---

## Windows (from a blank machine)

### Step 1 — Open the Command Prompt

Press `Win + R`, type `cmd`, and press `Enter`.

### Step 2 — Install uv

Copy this one line into the `cmd` window and press `Enter`:

```bat
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Wait until it finishes and shows a success message.

### Step 3 — Close and reopen the Command Prompt

This is important: the new program `uv` is only available in a **fresh**
window. Close the `cmd` window and open it again (Step 1).

### Step 4 — Install fs-tool

Copy this line and press `Enter`:

```bat
uv tool install fs-tool-cli
```

The first run downloads a suitable Python automatically, then installs
fs-tool. This can take a minute.

### Step 5 — Check that it works

```bat
fs-tool --version
```

You should see something like `fs-tool 1.2.0`. Done — fs-tool is installed.

### Step 6 — Try it on a folder

```bat
fs-tool --plain inspect tree %USERPROFILE%\Documents
```

This lists the files and folders in your Documents directory.

---

## Linux (from a blank machine)

### Step 1 — Open a terminal

Use your distribution's terminal application.

### Step 2 — Install uv

Copy this line and press `Enter`:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

If your system has no `curl`, use this instead:

```bash
wget -qO- https://astral.sh/uv/install.sh | sh
```

### Step 3 — Close and reopen the terminal

The new program `uv` is only available in a **fresh** terminal. Close it and
open a new one.

### Step 4 — Install fs-tool

```bash
uv tool install fs-tool-cli
```

The first run downloads a suitable Python automatically, then installs
fs-tool.

### Step 5 — Check that it works

```bash
fs-tool --version
```

You should see something like `fs-tool 1.2.0`. Done — fs-tool is installed.

### Step 6 — Try it on a folder

```bash
fs-tool --plain inspect tree ~/Documents
```

---

## Alternative without uv (install Python first)

If you prefer not to use uv, install Python and use `pip` instead.

### Windows

1. Go to <https://www.python.org/downloads/windows/>.
2. Download the installer and run it.
3. **On the first screen, tick the box "Add python.exe to PATH"**, then click
   "Install Now".
4. Close and reopen the Command Prompt.
5. Install fs-tool:

   ```bat
   pip install fs-tool-cli
   ```

6. Check it:

   ```bat
   fs-tool --version
   ```

### Linux

Use your distribution's package manager to install Python 3.11 or newer, then:

```bash
pip install --user fs-tool-cli
```

If `fs-tool` is not found afterwards, add Python's user scripts directory to
your `PATH`, or run it as `python -m fs_tool` instead.

---

## Optional extras

The base install is enough for everything in the [command-line
interface](cli.md). Two optional feature groups add more format support:

| Extra | Adds | Install command |
|---|---|---|
| `metadata` | PDF metadata, page structure and text extraction | `uv tool install "fs-tool-cli[metadata]"` |
| `image` | Image metadata and YOLO object detection | `uv tool install "fs-tool-cli[image]"` |

With `pip` the equivalent is `pip install "fs-tool-cli[metadata]"` or
`pip install "fs-tool-cli[image]"`.

Missing optional dependencies never break fs-tool. Run `fs-tool capabilities`
to see what is available, and `fs-tool setup --all` to prepare optional
resources. See [Setup](setup.md) for details.

---

## Updating and uninstalling

Update to the latest version:

```bash
uv tool upgrade fs-tool-cli
```

Remove it again:

```bash
uv tool uninstall fs-tool-cli
```

---

## Troubleshooting

**`fs-tool` is not recognized as an internal or external command**
(or `command not found` on Linux):

- You probably did not open a **new** terminal after installing. Close the
  window and open a fresh one.
- If it still fails, run `uv tool update-shell` and reopen the terminal so
  the install directory is added to your `PATH`.

**`uv` is not recognized:**

- Same cause: open a new terminal after the uv installation step.

**PowerShell blocks the install script on Windows:**

- The command in Step 2 already passes `-ExecutionPolicy ByPass` for that one
  command, so it does not change your system settings. If a corporate policy
  still blocks it, use the `pip` route in the section above instead.

**I want to run it without installing anything:**

- Use `uvx --from fs-tool-cli fs-tool --help` (or `uv tool run --from fs-tool-cli
  fs-tool ...`) to run the tool in a temporary environment without a permanent
  install.