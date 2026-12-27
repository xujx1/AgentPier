#!/usr/bin/env bash
# Build on a clean Linux amd64 runner. Only the tagged source and notices enter the build.
set -euo pipefail
cd "$(dirname "$0")/.."
revision=af05e025c9ddc9a3815de0b2a057ba84646a6926
source_url=https://github.com/xujx1/AgentPier
test "$IMAGE" = ghcr.io/xujx1/agentpier:v0.1.1
git fetch --depth=1 --no-tags "$source_url.git" refs/tags/v0.1.1
test "$(git rev-parse 'FETCH_HEAD^{commit}')" = "$revision"
stage=$(mktemp -d)
export COMPOSE_PROJECT_NAME="agentpier-build-${GITHUB_RUN_ID:?}"
trap 'rm -rf "$stage"' EXIT
git archive "$revision" | tar -x -C "$stage"
cp runtime/IMAGE-NOTICES.txt "$stage/"
cd "$stage"
cat >> .dockerignore <<'EOF'

!LICENSE
!THIRD_PARTY.md
!IMAGE-NOTICES.txt
!runtime/engine/package-lock.json
!runtime/pi/package-lock.json
EOF
cat >> Dockerfile <<'EOF'

COPY --chmod=644 LICENSE THIRD_PARTY.md IMAGE-NOTICES.txt /usr/share/doc/agentpier/
COPY --chmod=644 runtime/engine/package-lock.json /usr/share/doc/agentpier/engine/
COPY --chmod=644 runtime/pi/package-lock.json /usr/share/doc/agentpier/pi/
EOF
sh scripts/prepare-runtime.sh
chmod -R a+rX .local/engine/assets/node_modules .local/pi/node_modules
docker build --network=none --platform linux/amd64 \
    --label "org.opencontainers.image.source=$source_url" \
    --label "org.opencontainers.image.revision=$revision" \
    --label "org.opencontainers.image.version=v0.1.1" \
    --label "org.opencontainers.image.description=AgentPier — Turn Skills into APIs." \
    -t "$IMAGE" .
docker run --rm -i --network none --entrypoint python "$IMAGE" - < tests/pipeline_container.py
sed -i "s|image: agentpier-runtime:local|image: $IMAGE|" compose.yaml
trap 'docker compose down --volumes; rm -rf "$stage"' EXIT
docker compose up --no-build -d --wait --wait-timeout 180
curl -fsS http://127.0.0.1:18787/ | grep 'AgentPier' >/dev/null
curl -fsS http://127.0.0.1:18787/manage.i18n.js -o served-i18n.js
cmp agentpier/manage.i18n.js served-i18n.js
