#!/usr/bin/env bash
# The move of Cover Studio to the service user `cover` (ADR-182, docs/plans/service-user-cover.md,
# question #132; owner's choices 10 Dec 2026: user `cover`, rootless Docker for dev, dev keeps
# `sudo ALL` with a password and NOPASSWD only for `systemctl restart cover-web`).
#
# This script never changes anything. It prints the steps for a person (with sudo), or checks.
#
#   scripts/move-to-cover-user.sh               the steps in order, with checks between them, and the undo
#   scripts/move-to-cover-user.sh --undo        only the undo
#   scripts/move-to-cover-user.sh --check       as dev, no sudo, read-only: what is ready, what is
#                                               not (user, group, folders, the built release, the
#                                               secrets file's variable NAMES against deploy/.env,
#                                               rootless Docker, the unit); exit 1 when something
#                                               is wrong, TODO lines are the steps still to do
#   scripts/move-to-cover-user.sh --trial-unit  a unit file for a trial run as `cover` on port 18080
#                                               with empty data, before the switch (step 4)
#
# Paths: COVER_REPO (~/cover-pattern-engine), and the version to move with (default: the live one).
set -euo pipefail

ME=$(id -un)
HERE=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)  # this checkout (its unit file)
REPO=${COVER_REPO:-$HOME/cover-pattern-engine}
SRV=${COVER_SRV:-/srv/cover}  # (COVER_SRV, COVER_ETC: for the tests only)
ETC=${COVER_ETC:-/etc/cover}
ENVFILE=$ETC/cover.env
UNIT=/etc/systemd/system/cover-web.service
HEALTH=http://127.0.0.1:8080/api/health
SELF=$REPO/scripts/move-to-cover-user.sh
TRIAL_PORT=18080
live_version() { basename "$(readlink -f "$HOME/releases/current" 2>/dev/null || echo none)"; }
VER=${COVER_MOVE_VERSION:-$(live_version)}

# the variable names in an env file (never a value): NAME=..., also `export NAME=...`
env_names() {
  sed -nE 's/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=.*/\2/p' "$1" |
    sort -u
}

trial_unit() {
  local rel=$SRV/releases/$VER
  [ -f "$rel/deploy/cover-web.service" ] || {
    echo "move: $rel is not built yet (step 3)" >&2
    exit 1
  }
  echo "# a trial of $VER as user cover on 127.0.0.1:$TRIAL_PORT with empty data (ADR-182);"
  echo "# made from $rel/deploy/cover-web.service by scripts/move-to-cover-user.sh --trial-unit"
  sed -e "s|^Description=.*|Description=Cover Studio trial as user cover ($VER)|" \
    -e "s|^WorkingDirectory=.*|WorkingDirectory=$rel|" \
    -e "s|^ExecStart=.*|ExecStart=$rel/.venv/bin/cover-web|" \
    -e "s|^Environment=COVER_DATA_DIR=.*|Environment=COVER_DATA_DIR=$SRV/trial-data|" \
    -e "s|^ReadWritePaths=.*|ReadWritePaths=$SRV/trial-data|" \
    -e "s|^Environment=COVER_PORT=.*|Environment=COVER_PORT=$TRIAL_PORT|" \
    -e "s|^Restart=.*|Restart=no|" \
    -e '/^\[Install\]/,$d' \
    -e '/^#/d' "$rel/deploy/cover-web.service"
}

# ---------------------------------------------------------------------------------------- check
n_bad=0
n_todo=0
ok() { printf '  ok    %s\n' "$*"; }
todo() { printf '  TODO  %s\n' "$*"; n_todo=$((n_todo + 1)); }
bad() { printf '  BAD   %s\n' "$*"; n_bad=$((n_bad + 1)); }
info() { printf '  info  %s\n' "$*"; }
mode_of() { stat -c '%U:%G %a' "$1" 2>/dev/null || echo "?"; }
expect_dir() {  # path owner:group mode what
  local got
  if [ ! -d "$1" ]; then todo "$1 missing ($4; step 1)"; return; fi
  got=$(mode_of "$1")
  if [ "$got" = "$2 $3" ]; then ok "$1 $got"; else bad "$1 is $got, expected $2 $3 ($4)"; fi
}
in_group() { getent group "$1" | cut -d: -f4 | tr ',' '\n' | grep -qx "$ME"; }

check() {
  local phase unit_user unit_wd
  unit_user=$(systemctl show -p User --value cover-web 2>/dev/null || true)
  unit_wd=$(systemctl show -p WorkingDirectory --value cover-web 2>/dev/null || true)
  if [ "$unit_user" = cover ]; then phase=after; else phase=before; fi
  echo "cover-web runs as ${unit_user:-?} from ${unit_wd:-?}: ${phase} the switch; version $VER"
  [ "$ME" != root ] || bad "run --check as dev, not as root"

  echo "user and group"
  if getent passwd cover >/dev/null; then
    local sh
    sh=$(getent passwd cover | cut -d: -f7)
    case "$sh" in */nologin|*/false) ok "user cover exists, shell $sh" ;;
      *) bad "user cover has the shell $sh (expected /usr/sbin/nologin)" ;; esac
    getent group sudo | cut -d: -f4 | tr ',' '\n' | grep -qx cover && bad "cover is in the group sudo"
    getent group docker | cut -d: -f4 | tr ',' '\n' | grep -qx cover && bad "cover is in the group docker"
  else
    todo "user cover (step 1)"
  fi
  if getent group cover >/dev/null; then
    if in_group cover; then ok "$ME is in the group cover"; else todo "$ME into the group cover (step 1)"; fi
    if id -nG | tr ' ' '\n' | grep -qx cover; then ok "this login has the group cover"
    elif in_group cover; then todo "this login does not have the group cover yet: log out and in (or use: sg cover -c '...')"; fi
  else
    todo "group cover (step 1)"
  fi

  echo "folders"
  [ -d $SRV ] && ok "$SRV $(mode_of $SRV)" || todo "$SRV missing (step 1)"
  expect_dir $SRV/releases "$ME:cover" 2750 "the code"
  expect_dir $SRV/python "$ME:cover" 2750 "the releases' Python"
  if [ "$phase" = after ] || [ -d $SRV/data ]; then
    expect_dir $SRV/data cover:cover 2770 "the data"
  else
    ok "$SRV/data not there yet: ~/cover-data is moved there at the switch (step 5)"
  fi
  expect_dir $ETC root:cover 750 "the secrets"
  local f
  for f in cover-data:$SRV/data releases:$SRV/releases; do
    local link=$HOME/${f%%:*} target=${f#*:}
    if [ -L "$link" ]; then
      [ "$(readlink "$link")" = "$target" ] && ok "~/${f%%:*} -> $target" || bad "~/${f%%:*} -> $(readlink "$link"), expected $target"
    elif [ -d "$link" ]; then
      [ "$phase" = before ] && ok "~/${f%%:*} is still a folder (becomes a link at step 5)" ||
        bad "~/${f%%:*} is a folder but the service runs from $SRV"
    else
      bad "~/${f%%:*} missing"
    fi
  done
  if [ -L "$REPO/models" ]; then
    [ "$(readlink "$REPO/models")" = "$SRV/data/models" ] && ok "repo models -> $SRV/data/models" ||
      bad "repo models -> $(readlink "$REPO/models"), expected $SRV/data/models"
  elif [ -d "$REPO/models" ]; then
    [ "$phase" = before ] && ok "repo models/ is still a folder (moved into the data at step 5)" ||
      bad "repo models/ is a folder but the service (no /home) needs it in $SRV/data/models"
  fi
  if [ "$phase" = after ] && [ -d $SRV/data ]; then
    if [ -w $SRV/data ] && [ -r $SRV/data/app.db ] && [ -w $SRV/data/app.db ]; then
      ok "$ME reads and writes the data and app.db ($(mode_of $SRV/data/app.db))"
    else
      bad "$ME cannot write $SRV/data or app.db ($(mode_of $SRV/data/app.db)): group cover in this login? app.db 660?"
    fi
  fi
  local avail
  avail=$(df -P -BG /srv 2>/dev/null | awk 'NR==2 {print $4+0}')
  [ "${avail:-0}" -ge 6 ] && ok "${avail} GB free on /srv (a release with its Python: about 3 GB)" ||
    bad "only ${avail:-?} GB free on /srv"

  echo "the release $VER"
  if [ "$VER" = none ]; then
    bad "no live release found (~/releases/current)"
  elif git -C "$REPO" cat-file -e "$VER:scripts/move-to-cover-user.sh" 2>/dev/null; then
    ok "$VER has the code for the move (ADR-182)"
  else
    todo "$VER predates ADR-182: release the branch ai/cover-user first (scripts/release.sh), then move with that version"
  fi
  local rel=$SRV/releases/$VER py
  if [ -d "$rel/.venv" ]; then
    py=$(readlink -f "$rel/.venv/bin/python" || true)
    case "$py" in
      /home/*|"") bad "$rel's Python is ${py:-missing}: not visible to the service (build again: step 3)" ;;
      *) ok "$rel built, Python $py" ;;
    esac
    if head -1 "$rel/.venv/bin/cover-web" | grep -q '^#!/home/'; then bad "$rel/.venv/bin/cover-web starts from /home"; fi
    [ "$(stat -c %G "$rel")" = cover ] && ok "$rel group cover" || bad "$rel group $(stat -c %G "$rel"), expected cover"
    [ "$(readlink "$SRV/releases/current" 2>/dev/null)" != "" ] && ok "$SRV/releases/current -> $(readlink $SRV/releases/current)" ||
      todo "$SRV/releases/current (made by step 3)"
  else
    todo "$VER not built in $SRV/releases (step 3)"
  fi

  echo "secrets (names only, never values)"
  local repo_env=$REPO/deploy/.env
  if [ -L "$repo_env" ] && [ "$(readlink "$repo_env")" = "$ENVFILE" ]; then
    ok "deploy/.env -> $ENVFILE: one file for the app and dev's tools"
  fi
  if [ ! -r "$repo_env" ]; then
    bad "$repo_env not readable"
  elif ! stat "$ENVFILE" >/dev/null 2>&1; then
    if [ -x $ETC ] || ! [ -d $ETC ]; then todo "$ENVFILE missing (steps 4 and 5)"; else
      info "cannot look into $ETC from this login (group cover: log out and in)"; fi
  else
    local got
    got=$(mode_of "$ENVFILE")
    [ "$got" = "root:cover 640" ] && ok "$ENVFILE $got" || bad "$ENVFILE is $got, expected root:cover 640"
    if [ -r "$ENVFILE" ]; then
      local missing extra
      missing=$(comm -23 <(env_names "$repo_env") <(env_names "$ENVFILE") | tr '\n' ' ')
      extra=$(comm -13 <(env_names "$repo_env") <(env_names "$ENVFILE") | tr '\n' ' ')
      if [ -z "$missing" ]; then ok "every name in deploy/.env is in $ENVFILE ($(env_names "$ENVFILE" | wc -l) names)"
      else bad "missing in $ENVFILE: $missing(copy deploy/.env again: step 5g)"; fi
      [ -z "$extra" ] || info "only in $ENVFILE, not in deploy/.env: $extra"
      for n in TURNSTILE_SECRET_KEY TURNSTILE_SITE_KEY; do
        env_names "$ENVFILE" | grep -qx "$n" && ok "$n named in $ENVFILE" || info "$n not in $ENVFILE"
      done
    else
      info "$ENVFILE not readable from this login (group cover: log out and in)"
    fi
  fi

  echo "the unit"
  local u k before
  for u in "$HERE/deploy/cover-web.service" "$SRV/releases/$VER/deploy/cover-web.service"; do
    [ -f "$u" ] || continue
    before=$n_bad
    for k in User=cover Group=cover ProtectHome=yes ProtectSystem=strict ReadWritePaths=$SRV/data \
      PrivateTmp=true NoNewPrivileges=true UMask=0007 EnvironmentFile=$ENVFILE \
      WorkingDirectory=$SRV/releases/current; do
      grep -qx "$k" "$u" || bad "$u lacks $k"
    done
    grep -v '^#' "$u" | grep -q '/home' && bad "$u names /home"
    [ "$n_bad" -gt "$before" ] || ok "$u: user cover, the hardening, no /home"
  done
  if [ "$phase" = after ]; then
    [ "$unit_wd" = "$SRV/releases/current" ] && ok "the service runs from $unit_wd" || bad "the service runs from $unit_wd"
    systemctl is-active -q cover-web && ok "cover-web active" || bad "cover-web not active"
    local body
    body=$(curl -fsS -m 3 "$HEALTH" 2>/dev/null || true)
    [ -n "$body" ] && ok "health: $body" || bad "no answer on $HEALTH"
  else
    [ "$unit_user" = "$ME" ] && ok "today's unit runs as $ME (undo target: deploy/cover-web-dev.service)"
  fi
  if ss -ltn 2>/dev/null | grep -q ":$TRIAL_PORT "; then info "port $TRIAL_PORT in use (the trial, step 4, needs it)"; fi
  if [ -e "$HOME/cover-data/rounds/.lock" ] && ! flock -n "$HOME/cover-data/rounds/.lock" true 2>/dev/null; then
    info "a Claude round is running now: not the moment for the switch"
  fi

  echo "rootless Docker for $ME"
  local sock=/run/user/$(id -u)/docker.sock
  command -v newuidmap >/dev/null && ok "newuidmap (uidmap)" || todo "sudo apt-get install -y uidmap slirp4netns (step 0)"
  command -v slirp4netns >/dev/null && ok "slirp4netns" || todo "slirp4netns missing (step 0)"
  grep -q "^$ME:" /etc/subuid && ok "subordinate ids for $ME" || bad "no line for $ME in /etc/subuid"
  [ "$(loginctl show-user "$ME" -p Linger --value 2>/dev/null)" = yes ] && ok "linger on" || todo "sudo loginctl enable-linger $ME (step 0)"
  if [ -S "$sock" ] && DOCKER_HOST=unix://$sock docker info --format '{{.SecurityOptions}}' 2>/dev/null | grep -q rootless; then
    ok "rootless Docker answers on $sock"
    systemctl --user is-enabled -q docker 2>/dev/null && ok "docker.service (user) enabled" || todo "systemctl --user enable docker (step 7)"
    grep -qs 'DISABLE_HOST_LOOPBACK=false' "$HOME"/.config/systemd/user/docker.service.d/*.conf &&
      ok "containers reach the host's 127.0.0.1 as 10.0.2.2 (make e2e)" ||
      todo "the host-loopback override for make e2e (step 7)"
    [ "$(docker context show 2>/dev/null)" = rootless ] && ok "docker context rootless" || todo "docker context use rootless (step 7)"
  else
    todo "rootless Docker is not running (step 7)"
  fi
  if in_group docker; then
    todo "$ME is still in the group docker (root without a password): remove after rootless works (step 8)"
  else
    ok "$ME is not in the group docker"
  fi

  echo
  if [ "$n_bad" -gt 0 ]; then echo "check: $n_bad wrong, $n_todo to do"; exit 1; fi
  echo "check: nothing wrong, $n_todo to do"
}

# ---------------------------------------------------------------------------------------- steps
undo() {
  cat <<EOF
==== Undo (as long as ~/releases.old and $ETC/cover-web.service.before-cover exist) ==========
Downtime about 2 minutes. Data written since the switch is kept: the same folder moves back.

  sudo systemctl stop cover-web
  sudo install -m 644 $ETC/cover-web.service.before-cover $UNIT \\
    || sudo install -m 644 $REPO/deploy/cover-web-dev.service $UNIT
  sudo systemctl daemon-reload
  # the data and the models back into the home folder (the links go first)
  rm $HOME/cover-data $REPO/models
  test ! -e $REPO/models && sudo mv $SRV/data/models $REPO/models
  test ! -e $HOME/cover-data && sudo mv $SRV/data $HOME/cover-data
  sudo chown -R $ME:$ME $HOME/cover-data $REPO/models
  sudo find $HOME/cover-data $REPO/models -type d -perm -2000 -exec chmod g-s {} +
  ln -s $REPO/models $HOME/cover-data/models
  # the releases: the old folder (its current: the version of the switch, built for dev; a
  # release made in /srv after the switch is not in it: release it again after the undo)
  rm $HOME/releases && mv $HOME/releases.old $HOME/releases
  # the secrets: only if step 6 was done (deploy/.env a link to $ENVFILE). A key changed in
  # $ENVFILE since the switch: copy it back first (sudo cat $ENVFILE)
  [ ! -L $REPO/deploy/.env ] || { rm $REPO/deploy/.env && mv $REPO/deploy/.env.before-cover $REPO/deploy/.env; }
  sudo systemctl start cover-web
  for i in \$(seq 60); do curl -fsS $HEALTH && break; sleep 1; done; echo
  journalctl -u cover-web --since "-5 min" | grep config:      # the config check (ADR-172)
  # Docker, only if step 8 was done:  sudo usermod -aG docker $ME && docker context use default

The user cover, its group and $SRV may stay; remove them only when the move is given up:
  sudo rm -rf $SRV/releases $SRV/python $ETC && sudo userdel cover && sudo groupdel cover
EOF
}

steps() {
  local rel=$SRV/releases/$VER
  cat <<EOF
Move of Cover Studio to the service user \`cover\` (ADR-182). Version: $VER (the live one now;
another: COVER_MOVE_VERSION=vX.Y.Z $SELF). It must be a release that has the code for the move
(branch ai/cover-user): --check says so. Run every block as $ME, in this order; between the
blocks the checks say whether to go on. Only step 5 takes the studio offline (about 2-3 minutes).
After each step:  $SELF --check

Before step 0: the branch ai/cover-user is merged and released as usual (scripts/release.sh, still
as $ME from ~/releases); that release is the one moved. Nothing below changes the code.

==== 0. Packages for rootless Docker (no downtime) ============================================
  sudo apt-get install -y uidmap slirp4netns
  sudo loginctl enable-linger $ME          # already on (measured 10 Dec); harmless to repeat

==== 1. User, group, folders (no downtime) ====================================================
  sudo useradd --system --user-group --home-dir /nonexistent --no-create-home \\
    --shell /usr/sbin/nologin cover
  sudo usermod -aG cover $ME              # takes effect at the next login; 'sg cover' meanwhile
  sudo install -d -o root -g root -m 755 $SRV
  sudo install -d -o $ME -g cover -m 2750 $SRV/releases $SRV/python
  sudo install -d -o root -g cover -m 750 $ETC
  # check: user cover, the folders ok; "this login does not have the group cover yet" is expected
  $SELF --check

==== 2. A backup (no downtime) ================================================================
  cd $REPO && make backup && cat $HOME/cover-data/last_backup.txt

==== 3. Build $VER into $SRV/releases (as $ME, no sudo, no downtime, a few minutes) =================
  # Python from $SRV/python, group cover, no /home path in it; current -> $VER there
  cd $REPO && sg cover -c "COVER_RELEASES=$SRV/releases scripts/release.sh --build $VER"
  COVER_RELEASES=$SRV/releases scripts/release.sh --check-build $VER
  $SELF --check                               # "the release $VER": all ok

==== 4. Trial as user cover on port $TRIAL_PORT, empty data (no downtime) ========================
  sudo install -o root -g cover -m 640 $REPO/deploy/.env $ENVFILE
  sudo install -d -o cover -g cover -m 2770 $SRV/trial-data
  $SELF --trial-unit | sudo tee /run/systemd/system/cover-web-trial.service >/dev/null
  sudo systemctl daemon-reload && sudo systemctl start cover-web-trial
  for i in \$(seq 60); do curl -fsS http://127.0.0.1:$TRIAL_PORT/api/health && break; sleep 1; done; echo
  #   expected: {"status":"ok",...,"release":"$VER"}
  journalctl -u cover-web-trial --no-pager | grep -E 'config:|Error|denied|Read-only' || true
  #   expected: no "denied" or "Read-only file system"; a "config: ..." line about the shop is
  #   only about the empty trial data. Not ok: stop here, send the journal to Claude.
  sudo systemctl stop cover-web-trial
  sudo rm /run/systemd/system/cover-web-trial.service && sudo systemctl daemon-reload
  sudo rm -rf $SRV/trial-data

==== 5. The switch (DOWNTIME about 2-3 minutes; a quiet moment, not 18:30 or 00:45-01:30) ========
  # a. nothing writing the data: no round running, then stop the app
  flock -n $HOME/cover-data/rounds/.lock true && echo "no round running" || echo "WAIT: a round runs"
  sudo systemctl stop cover-web
  # b. the data and the live models (same disk: a rename, seconds) into $SRV/data
  sudo test ! -e $SRV/data && sudo mv $HOME/cover-data $SRV/data
  # the old link to the repo goes; only then the real folder takes its place
  sudo test -L $SRV/data/models && sudo rm $SRV/data/models && sudo mv $REPO/models $SRV/data/models
  sudo test -d $SRV/data/models -a ! -L $SRV/data/models && echo "models in the data"
  # c. the drawings' index the app reads (the repo's out/ is behind ProtectHome)
  sudo install -D -m 660 $REPO/out/drawings/covers-and-all/drawings.json $SRV/data/drawings/drawings.json
  # d. owner cover, group-writable for $ME, nobody else; new folders keep the group (setgid)
  sudo chown -R cover:cover $SRV/data
  sudo chmod -R u+rwX,g+rwX,o-rwx $SRV/data
  sudo find $SRV/data -type d -exec chmod g+s {} +
  sudo chmod 2770 $SRV/data
  # e. the links: every path in scripts, crons and docs keeps working
  ln -s $SRV/data $HOME/cover-data
  ln -s $SRV/data/models $REPO/models
  # f. the releases: the old folder stays for the undo
  mv $HOME/releases $HOME/releases.old && ln -s $SRV/releases $HOME/releases
  sg cover -c "cp $HOME/releases.old/history.log $SRV/releases/history.log && chmod 640 $SRV/releases/history.log"
  # g. the secrets: the whole deploy/.env of this moment (Turnstile keys included)
  sudo install -o root -g cover -m 640 $REPO/deploy/.env $ENVFILE
  # h. the new unit (the old one kept for the undo)
  sudo cp $UNIT $ETC/cover-web.service.before-cover
  sudo install -m 644 $rel/deploy/cover-web.service $UNIT
  sudo systemctl daemon-reload && sudo systemctl start cover-web
  # i. checks: health as $VER, the config check, the user, the rights
  for i in \$(seq 60); do curl -fsS $HEALTH && break; sleep 1; done; echo
  #   expected: {"status":"ok",...,"release":"$VER"}; nothing after a minute: the undo below
  journalctl -u cover-web --since "-5 min" --no-pager | grep config:
  #   the config check (ADR-172): no line about TURNSTILE_SECRET_KEY means it is picked up;
  #   "config: ... TURNSTILE_SECRET_KEY is not set" means it is not ($ENVFILE, then restart)
  journalctl -u cover-web --since "-5 min" --no-pager | grep -iE 'denied|read-only' || echo "no permission errors"
  systemctl show cover-web -p User -p WorkingDirectory -p ProtectHome -p ProtectSystem
  sudo -u cover test -w $SRV/data/app.db && echo "cover writes app.db"
  sudo -u cover test -r $REPO/deploy/.env && echo "WRONG: cover reads the repo" || echo "cover cannot read the repo"
  stat -c '%U:%G %a %n' $SRV/data $SRV/data/app.db      # cover:cover 2770, cover:cover 660
  sg cover -c "touch $HOME/cover-data/.dev-write-test && rm $HOME/cover-data/.dev-write-test" && echo "$ME writes the data"
  curl -fsS https://covers.suns.nu/api/health; echo
  $SELF --check
  # The watchdog may mail "cover-web" once during the switch and "opgelost" after.
  # Every $ME process started before step 1 lacks the group cover and can no longer write
  # ~/cover-data: end the tmux server (tmux kill-server: its new windows inherit the old groups) and
  # the Claude sessions, log out, log in again. The crons get the group by themselves.

==== 6. One secrets file (after the next login of $ME; no downtime) =============================
  # dev's own tools (AI CLI, film/kling/veo, rounds) read the same file as the app from now on
  mv $REPO/deploy/.env $REPO/deploy/.env.before-cover && ln -s $ENVFILE $REPO/deploy/.env
  $SELF --check                               # "deploy/.env -> $ENVFILE"
  # From now on a secret is changed in one place:
  #   sudoedit $ENVFILE && sudo systemctl restart cover-web
  #   journalctl -u cover-web --since "-2 min" | grep config:

==== 7. Rootless Docker for $ME (as $ME, no sudo, no downtime) ====================================
  dockerd-rootless-setuptool.sh install    # makes and starts ~/.config/systemd/user/docker.service
  mkdir -p ~/.config/systemd/user/docker.service.d
  printf '[Service]\\nEnvironment=DOCKERD_ROOTLESS_ROOTLESSKIT_DISABLE_HOST_LOOPBACK=false\\n' \\
    > ~/.config/systemd/user/docker.service.d/host-loopback.conf
  systemctl --user daemon-reload && systemctl --user enable docker && systemctl --user restart docker
  docker context use rootless
  docker info --format '{{.SecurityOptions}}'          # shows name=rootless
  # the images come again into ~/.local/share/docker (the Playwright image is about 2 GB)
  cd $REPO && make e2e                                   # the browser flow through 10.0.2.2
  NAME=rootless-check scripts/film/blender.sh --version   # Blender in the container, files as $ME
  $SELF --check

==== 8. dev out of the docker group (only after step 7 works) ====================================
  sudo gpasswd -d $ME docker               # from the next login on; the crons at once
  sudo -k                                   # dev keeps sudo ALL with a password and the one
                                            # NOPASSWD line (systemctl restart cover-web): unchanged
  $SELF --check                               # "$ME is not in the group docker"

==== 9. After a week without problems ==========================================================
  rm -rf $HOME/releases.old                 # git worktree prune forgets them (housekeeping)
  rm -f $REPO/deploy/.env.before-cover
  sudo rm $ETC/cover-web.service.before-cover

EOF
  undo
}

case "${1:-}" in
  "") steps ;;
  --undo) undo ;;
  --check) check ;;
  --trial-unit) trial_unit ;;
  -h|--help) sed -n '2,18p' "$SELF" ;;
  *) echo "usage: $SELF [--check | --undo | --trial-unit]" >&2; exit 2 ;;
esac
