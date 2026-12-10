#!/usr/bin/env bash
# A release of Cover Studio (ADR-053): the tested main gets a version tag, is built in its own
# folder (~/releases/<version>, with its own Python environment and web pages) and the app is
# switched over to it. The data (models, users, uploads) stays where it is, outside the
# releases, so every release sees the same data.
#
#   scripts/release.sh v1.0.0 "what is new, in one line"
#   scripts/release.sh --switch v1.0.0      only switch the app to a release built before
#   scripts/release.sh --build v1.0.0       only build an existing tag into $RELEASES (no tests,
#                                           tag, push or switch; the move to user `cover`, ADR-182)
#   scripts/release.sh --check-build v1.0.0 can the service as `cover` run that folder? (below)
#   scripts/rollback.sh                     back to the release before (see there)
#
# If the restart fails, or the app does not answer as that release within a minute, it is switched
# back to the release before at once, restarted, and the script says so (ADR-053, ADR-129).
#
# sudo: only `sudo systemctl restart cover-web` is allowed without a password on the server.
# The first install of the service file (cp + daemon-reload) needs a person: the script sees
# that before it changes anything and prints the commands instead of failing half-way.
#
# Where the releases live (ADR-182): $COVER_RELEASES or ~/releases, which after the move to the
# service user `cover` is a link to /srv/cover/releases (dev:cover 2750). The folder is used by its
# real path, so a release's Python environment never names /home (the service cannot see /home:
# ProtectHome). Outside the home folder the release gets its Python from /srv/cover/python
# ($COVER_PYTHON_DIR) and is made readable for the group `cover`, never for others.
set -euo pipefail

REPO=${COVER_REPO:-$HOME/cover-pattern-engine}
RELEASES=${COVER_RELEASES:-$HOME/releases}
HEALTH=${COVER_HEALTH_URL:-http://127.0.0.1:8080/api/health}
HEALTH_TRIES=${COVER_HEALTH_TRIES:-60}  # seconds to wait for the app to answer
UNIT=/etc/systemd/system/cover-web.service

die() { echo "release: $*" >&2; exit 1; }

mkdir -p "$RELEASES"
RELEASES=$(cd "$RELEASES" && pwd -P)  # the real folder: /srv/cover/releases, not ~/releases
case "$RELEASES/" in
  "$(cd "$HOME" && pwd -P)"/*) OUTSIDE_HOME=0 ;;
  *) OUTSIDE_HOME=1 ;;
esac
PYTHON_DIR=${COVER_PYTHON_DIR:-$(dirname "$RELEASES")/python}

check_build() {  # $1 = a release folder: would the service as `cover` (no /home) run it?
  local dir=$1 bad=() py
  [ -d "$dir/.venv" ] || die "${dir##*/} is not built in $RELEASES"
  [ "$OUTSIDE_HOME" = 1 ] || return 0  # in the home folder: the service runs as dev, as before
  py=$(readlink -f "$dir/.venv/bin/python" || true)
  case "$py" in /home/*|"") bad+=("its Python is ${py:-missing}") ;; esac
  head -1 "$dir/.venv/bin/cover-web" 2>/dev/null | grep -q '^#!/home/' &&
    bad+=("cover-web starts $(head -1 "$dir/.venv/bin/cover-web")")
  grep -qs '^/home/' "$dir"/.venv/lib/python*/site-packages/*.pth &&
    bad+=("a .pth file names /home")
  if [ "${#bad[@]}" -gt 0 ]; then
    printf 'release: %s would not run as user cover (no /home): %s\n' "${dir##*/}" "${bad[*]}" >&2
    return 1
  fi
}

share_with_group() {  # $1 = a release folder: the group of $RELEASES reads it, nobody else
  local dir=$1 group
  group=$(stat -c %G "$RELEASES")
  [ "$OUTSIDE_HOME" = 1 ] || return 0
  if [ "$group" != "$(id -gn)" ] && id -nG | tr ' ' '\n' | grep -qx "$group"; then
    chgrp -R "$group" "$dir"
  fi
  chmod -R g+rX,g-w "$dir"
  chmod o-rwx "$dir"
}

build() {  # $1 = an existing tag: its own folder with its own Python environment and web pages
  local ver=$1 dir=$RELEASES/$1
  [ ! -e "$dir" ] || die "$dir exists already"
  umask 0027  # the group (cover) reads the code, others nothing
  git -C "$REPO" worktree add --detach "$dir" "$ver"
  cd "$dir"
  # the data and the secrets stay outside the release (the service as `cover` uses neither link:
  # COVER_DATA_DIR and /etc/cover/cover.env, ADR-182)
  ln -s "$REPO/models" models
  ln -s "$REPO/out" out
  ln -s "$REPO/deploy/.env" deploy/.env
  local py=()
  if [ "$OUTSIDE_HOME" = 1 ] && [ -z "${UV_PYTHON_INSTALL_DIR:-}" ]; then
    [ -d "$PYTHON_DIR" ] && [ -w "$PYTHON_DIR" ] ||
      die "$PYTHON_DIR is missing or not writable: the releases outside the home folder need a Python there (scripts/move-to-cover-user.sh)"
    export UV_PYTHON_INSTALL_DIR=$PYTHON_DIR
  fi
  if [ -n "${UV_PYTHON_INSTALL_DIR:-}" ]; then
    uv python install --no-bin "$(cat .python-version)"
    py=(--managed-python)
  fi
  # production only (ADR-172): no test and lint tools in the live venv (the tests ran in the repo);
  # npm without install scripts: the only ones in apps/web's lock are esbuild's postinstall
  # (its binary comes from the optional @esbuild/<platform> package anyway) and macOS-only fsevents
  uv sync --all-packages --all-extras --frozen --no-dev "${py[@]}"
  (cd apps/web && npm ci --ignore-scripts --no-audit --no-fund && npm run build)
  if [ -n "${UV_PYTHON_INSTALL_DIR:-}" ]; then share_with_group "$UV_PYTHON_INSTALL_DIR"; fi
  share_with_group "$dir"
  check_build "$dir" || die "${dir##*/} is built but cannot run as user cover; nothing was switched"
}

healthy() {  # the app answers as release $1 within HEALTH_TRIES seconds
  local body
  for _ in $(seq "$HEALTH_TRIES"); do
    if body=$(curl -fsS -m 2 "$HEALTH" 2>/dev/null) &&
      { [ -z "${1:-}" ] || grep -q "\"release\": *\"$1\"" <<<"$body"; }; then
      return 0
    fi
    sleep 1
  done
  return 1
}

restart() {  # the one password-free sudo command; its failure is reported, not fatal here
  sudo -n systemctl restart cover-web
}

point() {  # ~/releases/current -> $1, atomically
  ln -sfn "$1" "$RELEASES/current.new"
  mv -T "$RELEASES/current.new" "$RELEASES/current"
}

needs_person() {  # the service does not run from ~/releases/current yet: print what a person runs
  local target=$1 workdir
  workdir=$(systemctl show -p WorkingDirectory --value cover-web)
  # the same folder by its real path (~/releases is a link to /srv/cover/releases, ADR-182)
  if [ "$(readlink -m "$workdir")" != "$(readlink -m "$RELEASES/current")" ]; then
    if grep -qx 'User=cover' "$target/deploy/cover-web.service" 2>/dev/null &&
      [ "$(systemctl show -p User --value cover-web)" != cover ]; then
      # this release's unit runs as `cover`, the server's does not yet: that is the move (ADR-182)
      echo "release: the service cover-web does not run as user cover from $RELEASES yet;" \
        "${target##*/} is built, nothing was switched. The move is a person's: run" \
        "scripts/move-to-cover-user.sh (it prints the steps) and --check" >&2
      exit 2
    fi
    # the first release: the service must run from ~/releases/current. Installing the service
    # file needs sudo with a password: a person does it, nothing is changed here
    cat >&2 <<EOF
release: the service cover-web does not run from $RELEASES/current yet. Installing its
service file needs a person (sudo with a password). ${target##*/} is built; nothing was switched. Run:

  cp $UNIT $RELEASES/cover-web.service.before
  ln -sfn $target $RELEASES/current
  sudo cp $target/deploy/cover-web.service $UNIT
  sudo systemctl daemon-reload
  sudo systemctl restart cover-web
  curl -fsS $HEALTH

and, if it does not answer: sudo cp $RELEASES/cover-web.service.before $UNIT &&
sudo systemctl daemon-reload && sudo systemctl restart cover-web
EOF
    exit 2
  fi
}

switch() {  # point ~/releases/current at $1 and restart the app; back to the one before if it fails
  local target=$RELEASES/$1 before prev
  [ -d "$target/.venv" ] || die "$1 is not built in $RELEASES"
  check_build "$target" || die "$1 not switched"
  before=$(readlink "$RELEASES/current" 2>/dev/null || true)
  prev=${before##*/}
  needs_person "$target"
  point "$target"
  local why=""
  if ! restart; then
    why="the restart failed"
  elif ! healthy "$1"; then
    why="it does not answer as $1 within ${HEALTH_TRIES} s"
  fi
  if [ -z "$why" ]; then
    echo "$(date '+%F %T') $1 live (before: $prev)" >> "$RELEASES/history.log"
    echo "release: $1 is live"
    return 0
  fi
  echo "release: $1 FAILED: $why" >&2
  if [ -z "$before" ] || [ "$before" = "$target" ]; then
    echo "release: no release before $1 to go back to; check 'journalctl -u cover-web'" >&2
    echo "$(date '+%F %T') $1 FAILED ($why), nothing to go back to" >> "$RELEASES/history.log"
    exit 1
  fi
  point "$before"
  if restart && healthy "$prev"; then
    echo "release: switched back to $prev automatically; $prev is live again" >&2
    echo "$(date '+%F %T') $1 FAILED ($why), switched back to $prev" >> "$RELEASES/history.log"
  else
    echo "release: switched back to $prev, but $prev does not answer either: check" \
      "'journalctl -u cover-web' (sudo systemctl restart cover-web)" >&2
    echo "$(date '+%F %T') $1 FAILED ($why), back to $prev which does not answer" \
      >> "$RELEASES/history.log"
  fi
  exit 1
}

case "${1:-}" in
  --switch)
    switch "${2:?which release, e.g. v1.0.0}"
    exit 0 ;;
  --check-build)
    check_build "$RELEASES/${2:?which release, e.g. v1.0.0}"
    echo "release: ${2} can run as user cover (or runs from the home folder as dev)"
    exit 0 ;;
  --build)  # an existing tag into $RELEASES; the first one there becomes its current
    ver=${2:?which release, e.g. v1.0.0}
    git -C "$REPO" rev-parse -q --verify "refs/tags/$ver" >/dev/null || die "no tag $ver"
    build "$ver"
    [ -e "$RELEASES/current" ] || point "$RELEASES/$ver"
    echo "release: $ver built in $RELEASES (current -> $(basename "$(readlink "$RELEASES/current")"))"
    exit 0 ;;
esac

ver=${1:?version, e.g. v1.0.0}
note=${2:?one line: what is new}
[[ $ver =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "a version looks like v1.2.3"
cd "$REPO"
[ "$(git branch --show-current)" = main ] || die "releases come from main"
[ -z "$(git status --porcelain --untracked-files=no)" ] || die "commit the changes first"
! git rev-parse -q --verify "refs/tags/$ver" >/dev/null || die "$ver exists already"
[ ! -e "$RELEASES/$ver" ] || die "$RELEASES/$ver exists already"

make test
# optional (ADR-161, off by default for now): a sample of the Desk-approved covers re-made with this
# engine on a staging copy; an unexplained change refuses the release. RELEASE_REGRESSION_SAMPLE=N
# chooses how many (default regression.sample). Report: out/regression/report.txt
if [ "${RELEASE_REGRESSION:-0}" = 1 ]; then
  regression_args=(--sample)
  [ -z "${RELEASE_REGRESSION_SAMPLE:-}" ] || regression_args+=("$RELEASE_REGRESSION_SAMPLE")
  COVER_DATA_DIR=${COVER_DATA_DIR:-$HOME/cover-data} \
    uv run python scripts/regression_check.py "${regression_args[@]}" ||
    die "approved covers changed or failed (out/regression/report.txt): fix the engine, or a person accepts the change (regression_check.py --accept MODEL --by NAME --why TEXT)"
fi
git tag -a "$ver" -m "$note"
git push origin main "$ver"

build "$ver"
switch "$ver"
