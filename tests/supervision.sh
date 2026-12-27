#!/bin/sh
# Only the disposable, unconnected test container created below is affected.
set -eu
image=${1:-agentpier-review:local}
case "${DOCKER_HOST:-unix:///var/run/docker.sock}" in unix:///*) ;; *) exit 2;; esac
cid=$(docker run --pull=never --init -d --network none --restart on-failure:3 \
    --tmpfs /tmp:mode=1777,size=128m --cap-drop ALL --security-opt no-new-privileges:true --platform linux/amd64 "$image")
trap 'docker rm -f "$cid" >/dev/null' EXIT
ready(){
  i=0
  while [ "$i" -lt 100 ]; do
    if [ "$(docker inspect --format '{{.RestartCount}}' "$cid")" -eq "$1" ] &&
       docker exec "$cid" python -m agentpier.box health >/dev/null 2>&1; then
      return 0
    fi
    i=$((i+1))
    sleep 1
  done
  echo "Boot or recovery failed" >&2
  return 1
}
ready 0
count=0
for component in temporal node; do
  docker exec -i "$cid" python - "$component" <<'PY'
import os, signal, sys
from pathlib import Path
targets = []
for d in Path('/proc').iterdir():
    if not d.name.isdigit():
        continue
    try:
        argv = (d / 'cmdline').read_bytes().split(b'\0')
    except FileNotFoundError:
        continue
    if Path(os.fsdecode(argv[0])).name == sys.argv[1]:
        if sys.argv[1] != 'node' or b'/app/agentpier/model.mjs' in argv:
            targets.append(int(d.name))
assert len(targets)==1, 'unexpected process list in isolated container'
os.kill(targets[0], signal.SIGTERM)
PY
  count=$((count+1))
  ready "$count"
  echo "PASS isolated restart after $component exit"
done
