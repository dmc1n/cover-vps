# Plan: a separate service user `cover` (owner, 10 Dec 2026, question #132: A)

Status: plan only. Nothing is changed on the server until Rick runs the sudo steps below.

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
3. **Code** moves to `/srv/cover/releases`, owner `dev`, group `cover`, mode 750: `cover` can read
   and run it, but not change it. `releases/current` stays a symlink, so `release.sh` and
   `rollback.sh` only need their `RELEASES` path.
4. **Secrets**: `deploy/.env` goes to `/etc/cover/cover.env` (root:cover, 640), read by systemd
   (`EnvironmentFile=`). The app no longer reads it from the home folder.
5. **`dev` leaves the docker group.** For the film, e2e and icon containers: **rootless Docker**
   for `dev` (recommended: no password, but no root either), or `sudo docker` with a password.
6. **sudo for `dev`**: keep `NOPASSWD` only for `systemctl restart cover-web`. Rick decides later
   whether `dev` keeps `sudo ALL` with a password; the rounds never use it.

## Steps for Rick (about 30 minutes, best at a quiet moment; the studio is offline for about 2 minutes)

The steps are written out for review. Claude prepares the code changes (paths in `release.sh`,
the unit file, `setup-vps.sh`) on a branch first, and tests them on a copy.

```
# 0. backup first
make backup

# 1. user, group, folders
sudo useradd --system --no-create-home --shell /usr/sbin/nologin cover
sudo usermod -aG cover dev            # log out and in again afterwards
sudo install -d -o cover -g cover -m 2770 /srv/cover/data
sudo install -d -o dev   -g cover -m 750  /srv/cover/releases
sudo install -d -o root  -g cover -m 750  /etc/cover

# 2. stop, move, link
sudo systemctl stop cover-web
sudo rsync -a ~/cover-data/ /srv/cover/data/ && sudo chown -R cover:cover /srv/cover/data && sudo chmod -R g+rwX /srv/cover/data
mv ~/cover-data ~/cover-data.old && ln -s /srv/cover/data ~/cover-data
rsync -a ~/releases/ /srv/cover/releases/ && mv ~/releases ~/releases.old && ln -s /srv/cover/releases ~/releases
sudo install -o root -g cover -m 640 ~/cover-pattern-engine/deploy/.env /etc/cover/cover.env

# 3. the new unit (prepared in deploy/cover-web.service on the branch)
sudo install -m 644 deploy/cover-web.service /etc/systemd/system/cover-web.service
sudo systemctl daemon-reload && sudo systemctl start cover-web
curl -s http://127.0.0.1:8080/api/health

# 4. docker out (only after rootless Docker works for the film and e2e scripts)
sudo gpasswd -d dev docker
```

**Undo:** stop cover-web, move `~/cover-data.old` and `~/releases.old` back (remove the links
first), reinstall the old unit file, then `daemon-reload` and start. Delete the `.old` folders only
after a week without problems.

## Open points (Claude prepares these, Rick only decides)

- Rootless Docker vs. `sudo docker` for the film and e2e containers.
- Whether `dev` keeps `sudo ALL` with a password.
- The `UMask` in the unit file becomes 0007 (group-writable), so cron jobs as `dev` can update
  files the app created.
