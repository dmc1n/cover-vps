# Sourced by the scripts that run a container (film/blender.sh, e2e.sh; app_icons.py's docstring):
# which Docker daemon, and as whom the container runs (ADR-182).
#
# - Rootless Docker for `dev` (the daemon runs as dev, no docker group, no root): its socket is
#   $XDG_RUNTIME_DIR/docker.sock (/run/user/1000/docker.sock). When DOCKER_HOST is unset and no
#   docker context other than "default" is chosen, that socket is used if it is there.
# - DOCKER_AS_ME: the flags that make the container's files yours on the host. With the system
#   daemon that is `--user uid:gid`. Rootless maps the container's root to you (uid 0 inside is
#   dev outside) and any other uid to an unnamed sub-uid (100000+): so there the container runs as
#   its root and no --user is given. A bind-mounted folder is written as dev either way.
# - DOCKER_ROOTLESS: 1 or 0. DOCKER_HOST_ADDR: the address a container uses to reach a server on
#   the host's 127.0.0.1 (127.0.0.1 with --network host on the system daemon; 10.0.2.2 for
#   rootless with slirp4netns and DOCKERD_ROOTLESS_ROOTLESSKIT_DISABLE_HOST_LOOPBACK=false).
# - DOCKER_NET: the network flags for a container that talks to that server. System daemon:
#   --network host. Rootless: none (the default bridge). There, --network host is rootlesskit's
#   own namespace, from which 10.0.2.2 does not answer (seen 10 Dec 2026); the bridge does.
#
# Only reads; changes nothing on the server.
_rootless_sock="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/docker.sock"
if [ -z "${DOCKER_HOST:-}" ] && [ -S "$_rootless_sock" ] &&
  [ "$(docker context show 2>/dev/null || echo default)" = default ]; then
  export DOCKER_HOST="unix://$_rootless_sock"
fi
unset _rootless_sock
if docker info --format '{{.SecurityOptions}}' 2>/dev/null | grep -q 'name=rootless'; then
  DOCKER_ROOTLESS=1
  DOCKER_AS_ME=()
  DOCKER_NET=()
  DOCKER_HOST_ADDR=${DOCKER_HOST_ADDR:-10.0.2.2}
else
  DOCKER_ROOTLESS=0
  DOCKER_AS_ME=(--user "$(id -u):$(id -g)")
  DOCKER_NET=(--network host)
  DOCKER_HOST_ADDR=${DOCKER_HOST_ADDR:-127.0.0.1}
fi
export DOCKER_ROOTLESS DOCKER_HOST_ADDR
