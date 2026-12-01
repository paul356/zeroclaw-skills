# zeroclaw-pack

Installs `skills/` and `tools/` into an existing ZeroClaw config directory (default `~/.zeroclaw`).

## One-step install

### Option A: git clone (git + network available)

```bash
git clone https://github.com/paul356/zeroclaw-skills.git
cd zeroclaw-skills && ./install.sh --restart
```

### Option B: zip (offline distribution, no git on the target)

Build the zip in the repo first — the **packager** step:

```bash
./make-zip.sh                 # → zeroclaw-pack-YYYYMMDD.zip (today's date)
./make-zip.sh --with-binary   # optional: bundle this machine's zeroclaw binary
```

Send the zip over; on the target machine it is one command:

```bash
unzip zeroclaw-pack-YYYYMMDD.zip -d ~/zeroclaw-pack
cd ~/zeroclaw-pack/zeroclaw-pack-YYYYMMDD && ./install.sh --restart
```

`install.sh` resolves `$HOME/.zeroclaw` (or `$ZEROCLAW_CONFIG_DIR`) itself, so no paths need editing and no manual sync / copy is required. Add `--config-dir DIR` only for a non-default location.

`make-zip.sh` only packs the current directory (excluding `.git`, `*.zip`, `bridge.env`, and other machine-private files); it does not fetch anything. Both options produce the same result.

## Where files land

| In the pack | Target | Notes |
|---|---|---|
| `skills/<name>/` | `<config>/shared/open-skills/skills/<name>/` | 91 skills, real directories |
| `tools/<name>/` | `<config>/shared/open-skills/tools/<name>/` | canonical copy of shared tools |
| `tools/<name>/` | `<config>/shared/open-skills/skills/<skill>/scripts/<name>/` | copied only into skills that reference it |
| — | `[skills]` in `<config>/config.toml` | three keys, see below |
| `mcp/bridge/` | `<config>/mcp/bridge/` | optional, skip with `--no-bridge` |

Those are the only paths written. Model, channels, secrets, `risk_profile`, agent identity files (AGENTS / SOUL / …) and skills unique to your machine are left untouched. `config.toml` is backed up to `config.toml.bak-<timestamp>` before editing and validated with `tomllib` afterwards; on failure the edit is rolled back.

## How skills are embedded

Skills go into the global `open_skills_dir` layer with a fixed layout:

```
<config>/shared/open-skills/
└── skills/
    ├── docx/
    │   └── SKILL.md
    ├── xlsx/
    │   └── SKILL.md
    └── ...
```

Matching `config.toml` entry:

```toml
[skills]
open_skills_enabled = true
open_skills_dir = "/home/<you>/.zeroclaw/shared/open-skills"   # must be absolute
allow_scripts = true
```

You never write this by hand: `install.sh` resolves `$HOME` and writes the real absolute path for that machine (`/root/...` if run as root). The `/home/<you>` above is only illustrative.

- One copy shared by every agent, including agents created later; no `skill_bundles` entry per agent.
- Synced with `rsync -a` (falls back to `cp -a`) without `--delete`: adds and overwrites only, keeps skills that exist only locally. Re-running is idempotent.
- Written as real directories, never symlinks.
- A same-named skill under `<agent>/workspace/skills/<name>/` takes precedence over the global copy.
- When upgrading, `--prune-workspace` moves byte-identical old copies into `shared/skills/_deleted/prune-<timestamp>/` and keeps anything that differs.

## How tools are embedded

Single source of truth is `tools/<name>/`, e.g. `tools/office/`. Install does two steps:

1. Sync everything to `<config>/shared/open-skills/tools/<name>/`.
2. Scan every skill's `*.py` / `*.sh`; where `from <name>…` or `import <name>` matches, copy `tools/<name>/` into `<config>/shared/open-skills/skills/<skill>/scripts/<name>/` (target cleared first).

Match regex: `^[[:space:]]*(from|import)[[:space:]]+<name>([.[:space:]]|$)`.

For pure CLI tools with no import, call them by absolute path in `SKILL.md`:

```
python ~/.zeroclaw/shared/open-skills/tools/<name>/<script>.py
```

After install, `*.sh` and `*.py` under `tools/` and the expanded skill `scripts/` are marked executable; `__pycache__` and `*.pyc` are not synced.

Current shared tools:

| Tool | Referenced by |
|---|---|
| `office/` | `docx`, `powerpoint`, `xlsx` |

## Adding content

Add a skill:

```bash
mkdir -p skills/<name>
# write skills/<name>/SKILL.md (plus scripts/ etc.)
./install.sh --restart
```

Add a shared tool:

```bash
mkdir -p tools/<name>          # one copy only, no duplicates inside skills
# reference it from skill scripts with from <name>... / import <name>
./install.sh --restart
```

A tool must run standalone and must not depend on files inside one specific skill directory.

## Options

| Flag | Effect |
|---|---|
| `--config-dir DIR` | Install into the given config dir; default `~/.zeroclaw` or `$ZEROCLAW_CONFIG_DIR` |
| `--dry-run` / `-n` | Report how many items would be added/updated, write nothing |
| `--restart` | Restart the daemon after install (reloads skills) |
| `--prune-workspace` | Remove old copies in agent workspaces that are identical to the global ones |
| `--no-bridge` | Leave `mcp/bridge` and the MCP part of `config.toml` alone |

The run ends with a self-check: skill count, tool list, an `office` import test, `zeroclaw skills list`, and TOML validation of `config.toml`.

## Packaging

```bash
./make-zip.sh                 # source + skills + tools + bridge
./make-zip.sh --with-binary   # also bundle the local zeroclaw binary
```

## Requirements

- ZeroClaw already installed and `<config>/config.toml` present.
- `python3` (3.11+ for the TOML validation step; older versions skip it).
- `rsync` if available, otherwise `cp -a`.