# Plan: a separate service user `cover` (owner, 10 Dec 2026, question #132: A)

Status: prepared on branch `ai/cover-user` (ADR-182). Nothing is changed on the server until Rick
runs the sudo steps; `scripts/move-to-cover-user.sh` prints them in order (with the checks between
them and the undo) and `--check` says, read-only and without sudo, what is ready.

## Decisions (Rick, 10 Dec 2026)

- **Plan A**: the service user `cover` runs cover-web; `dev` keeps the crons, rounds and sessions.
- **Rootless Docker** for `dev` (docker-ce-rootless-extras is installed); `dev` leaves the docker
  group only after rootless Docker works for the film, e2e and icon containers.
- **`dev` keeps `sudo ALL` with a password**; `NOPASSWD` stays only for
  `systemctl restart cover-web` (as today, release.sh needs it).

## Why

Today everything runs as `dev`: the studio app (cover-web), the cron jobs, the headless Claude
rounds and the interactive sessions. `dev` is in the `docker` group, which is root on this
machine without a password, and has `sudo ALL` with a password. A flaw in the app (upload,
agent API, MCP) or a round that is talked into something could therefore reach the whole server.
Security audit ADR-171 (host check) and review 10 Dec (F2) both name this.

## Today (measured 10 Dec 2026)

| What | Runs as | Writes |
|---|---|---|
| cover-web (systemd, `~/releases/current`) | dev | `~/cover-data` (1.4 GB) |
| watchdog (cron, 10 min), nightly_check (00:45) | dev | `~/cover-data` |
| housekeeping (03:30): backups, old releases | dev | `~/backups`, `~/releases`, `~/cover-data` |
| rounds daily 18:30 / weekly Mon 07:00 (`claude -p`) | dev | repo, `~/cover-data`, releases |
| releases (`scripts/release.sh`) | dev | `~/releases`, then `sudo systemctl restart cover-web` |
| docker users: film/Blender (`scripts/film/blender.sh`), e2e (`scripts/e2e.sh`), `make deploy`, app_icons | dev via the docker group | containers |

## Target

1. **`cover`**: a system user without a shell and without sudo or docker. It runs only cover-web.
   It owns the data. The service gets `ProtectHome=yes`, `ProtectSystem=strict`, and
   `ReadWritePaths=/srv/cover/data`, so the app cannot read `/home/dev` (repo, `.env` copies,
   `~/.claude`, SSH keys) or write its own code.
2. **Data** moves to `/srv/cover/data`, owner `cover:cover`, mode 2770 (setgid). `dev` is in the
   group `cover`, so the crons, scripts and rounds keep writing there. A symlink
   `~/cover-data → /srv/cover/data` keeps every path in scripts and docs working.
3. **Code** goes to `/srv/cover/releases`, owner `dev`, group `cover`, mode 2750: `cover` can read
   and run it, but not change it. `releases/current` stays a symlink; `~/releases` links there.
   The live version is built there again (its Python in `/srv/cover/python`), not copied.
4. **Secrets**: `deploy/.env` goes to `/etc/cover/cover.env` (root:cover, 640), read by systemd
   (`EnvironmentFile=`) and by the app's own reader (`COVER_ENV_FILE`). The app no longer reads
   it from the home folder; later `deploy/.env` becomes a link to it (one file).
5. **`dev` leaves the docker group.** For the film, e2e and icon containers: **rootless Docker**
   for `dev` (chosen 10 Dec).
6. **sudo for `dev`**: `sudo ALL` with a password stays (chosen 10 Dec); `NOPASSWD` only for
   `systemctl restart cover-web`. The rounds never use sudo.

## What the preparation found (10 Dec 2026)

Beyond the plan, the service as `cover` with `ProtectHome=yes` and `ProtectSystem=strict` needs:

- **The live models are in the repository**: `~/cover-data/models` is a link to
  `~/cover-pattern-engine/models` (9.1 GB, 464 covers). They move into `/srv/cover/data/models`;
  the repository's `models` becomes the link (`.gitignore` now ignores `/models` as a link too).
- **The releases' Python is under /home**: `.venv/bin/python` links to
  `~/.local/share/uv/python/...` and the scripts' first line names `/home/dev/releases/...`. A
  release copied to /srv would not start. So the live version is built again into
  `/srv/cover/releases` (`release.sh --build`), by its real path, with a Python in
  `/srv/cover/python` (`UV_PYTHON_INSTALL_DIR`); `release.sh --check-build` refuses a release
  that names /home. Old releases stay in `~/releases.old` for the undo.
- **Files only their owner could read**: `app.db` was set to 0600 at every start, and atomic
  writes (cover.json, the cutting view cache) were 0600 from `mkstemp`. With `cover` writing and
  `dev`'s crons reading (questions, nightly check, backup), both now follow the folder: app.db
  0660 in a setgid (shared) folder, else 0600 as before; atomic writes take the umask (0007 for
  the service, 0002 for dev and its crons through pam_umask).
- **The drawings' index** (`out/drawings/covers-and-all/drawings.json`, read for a drawing
  cover's furniture type) is copied to `<data>/drawings/drawings.json`, which is read first.
- **The secrets**: every reader (`coverapi.security`, `coverengine.ai`, `drape_gpu`) uses
  `env_file()`: `COVER_ENV_FILE` when set, else `deploy/.env`. The unit sets
  `EnvironmentFile=/etc/cover/cover.env` and `COVER_ENV_FILE` to the same file, so the config
  check (ADR-172) still reports a key that is not set or a line it cannot read, naming that file.
- **Caches**: no home for `cover`; `CacheDirectory=cover` gives `/var/cache/cover` (HOME,
  XDG_CACHE_HOME, MPLCONFIGDIR). Scratch goes to the private /tmp. Everything else the app
  writes is already in the data folder (cutview-cache, nest-cache, jobs, usage, regression).
- **Rootless Docker**: needs `uidmap` and `slirp4netns` (not installed). In rootless mode the
  container's "host" network is rootlesskit's own: `make e2e` reaches the app as 10.0.2.2 with
  `DOCKERD_ROOTLESS_ROOTLESSKIT_DISABLE_HOST_LOOPBACK=false`; and the container's root is `dev`
  on the host, so no `--user` (another uid would write as an unnamed sub-uid).
  `scripts/docker-env.sh` picks the daemon and the flags.

## Steps for Rick

The exact list is printed by `scripts/move-to-cover-user.sh` (it fills in the version and the
paths); `--check` after every step. In short:

0. `sudo apt-get install -y uidmap slirp4netns`; `sudo loginctl enable-linger dev` (already on).
1. User `cover` (system, no shell, no home), `dev` into the group `cover`, `/srv/cover/releases`
   and `/srv/cover/python` (dev:cover 2750), `/etc/cover` (root:cover 750).
2. `make backup`.
3. As dev: `sg cover -c "COVER_RELEASES=/srv/cover/releases scripts/release.sh --build vX.Y.Z"`
   (the live version, which must contain this branch).
4. Trial: the secrets to `/etc/cover/cover.env`, a transient `cover-web-trial` unit (the real one
   on port 18080 with empty data), health and journal checked, removed again.
5. **The switch (2-3 minutes offline)**: stop; `mv ~/cover-data /srv/cover/data` and the repo's
   models into it (same disk: renames); the drawings' index; `chown -R cover:cover`, group
   rwX, setgid folders; the links `~/cover-data`, `~/cover-pattern-engine/models`, `~/releases`
   (the old one as `~/releases.old`); the whole `deploy/.env` of that moment to
   `/etc/cover/cover.env`; the old unit kept as `/etc/cover/cover-web.service.before-cover`, the
   new one installed; start; health, `journalctl -u cover-web | grep config:`, the rights.
   Then end tmux and the sessions and log in again (the group).
6. One secrets file: `deploy/.env` becomes a link to `/etc/cover/cover.env`. From then on:
   `sudoedit /etc/cover/cover.env && sudo systemctl restart cover-web`, then
   `journalctl -u cover-web --since "-2 min" | grep config:`.
7. As dev: `dockerd-rootless-setuptool.sh install`, the host-loopback override,
   `systemctl --user enable docker`, `docker context use rootless`; `make e2e` and Blender.
8. Only then `sudo gpasswd -d dev docker`.
9. After a week: remove `~/releases.old`, `deploy/.env.before-cover` and the old unit copy.

**Undo** (`scripts/move-to-cover-user.sh --undo`, about 2 minutes offline): stop, the old unit
back, the data and models moved back (data written since is kept), owner dev again, `~/releases.old`
back, start. Docker: `sudo usermod -aG docker dev`.

## Still open

- Whether the app needs every key of `deploy/.env` (the Cloudflare and Kling keys are dev's
  tools'): `/etc/cover/cover.env` could hold only the app's keys later.
- More hardening (`MemoryDenyWriteExecute`, `SystemCallFilter`, `RestrictAddressFamilies`) once
  the app has run a while as `cover`: each needs a trial against numpy, OCP and the job children.
