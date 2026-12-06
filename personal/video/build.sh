#!/usr/bin/env bash
# ============================================================================
# Build and push the personal image for MiniMax H3 video (reference-only
# lean bundle, subject swap).
#
#   cd <repo root>
#   docker login                       # once
#   HUB_USER=<docker-hub-user> ./personal/video/build.sh
#
# Environment (all optional except HUB_USER):
#   HUB_USER      Docker Hub username                       (required)
#   TAG           image tag                                (default v1)
#   FORK_REPO     GitHub owner/repo of the template fork    (default $HUB_USER/comfyui-minimax)
#   FORK_BRANCH   branch of the fork to boot               (default hsanchez/video)
#   BASE_IMAGE    what to build FROM                       (default hearmeman/comfyui-minimax-template:v14)
#   PUSH          0 to build without pushing               (default 1)
#
# The entrypoint is generated from src/start_script.sh with only the template
# clone target rewritten, so the image's boot sequence is always the repo's
# own. The script refuses to build if any other line would change.
# ============================================================================
set -euo pipefail

cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

HUB_USER="${HUB_USER:?set HUB_USER to your Docker Hub username}"
IMAGE="docker.io/${HUB_USER}/comfyui-minimax-video"
TAG="${TAG:-v1}"
FORK_REPO="${FORK_REPO:-${HUB_USER}/comfyui-minimax}"
FORK_BRANCH="${FORK_BRANCH:-hsanchez/video}"
BASE_IMAGE="${BASE_IMAGE:-hearmeman/comfyui-minimax-template:v14}"
PUSH="${PUSH:-1}"

STAGE="personal/video/.build"
rm -rf "$STAGE"
mkdir -p "$STAGE"

# --- generate the personal entrypoint from the repo's own script ------------
sed -e "s#^TEMPLATE_URL=.*#TEMPLATE_URL=https://github.com/${FORK_REPO}.git#" \
    -e "s#^TEMPLATE_BRANCH=.*#TEMPLATE_BRANCH=${FORK_BRANCH}#" \
    src/start_script.sh > "$STAGE/start_script.sh"

# Only those two lines may differ. Upstream moving anything else in the
# entrypoint has to be a deliberate, reviewed change here, not a silent one.
changed="$(diff src/start_script.sh "$STAGE/start_script.sh" | grep -c '^[<>]' || true)"
if [ "$changed" -ne 4 ]; then
    echo "FATAL: expected only TEMPLATE_URL/TEMPLATE_BRANCH to change, ${changed} diff lines."
    diff src/start_script.sh "$STAGE/start_script.sh" || true
    exit 1
fi

echo "Image:      ${IMAGE}:${TAG}"
echo "Base:       ${BASE_IMAGE}"
echo "Template:   https://github.com/${FORK_REPO}.git @ ${FORK_BRANCH}"
echo "Registry:   docker.io/${HUB_USER}"

# --- build -----------------------------------------------------------------
docker build \
    --platform linux/amd64 \
    --build-arg BASE_IMAGE="${BASE_IMAGE}" \
    --build-arg TEMPLATE_REPO="${FORK_REPO}" \
    --build-arg TEMPLATE_BRANCH="${FORK_BRANCH}" \
    -f personal/video/Dockerfile \
    -t "${IMAGE}:${TAG}" \
    "$STAGE"

# --- push ------------------------------------------------------------------
if [ "$PUSH" = "1" ]; then
    docker push "${IMAGE}:${TAG}"
    echo "Pushed ${IMAGE}:${TAG}"
else
    echo "Built ${IMAGE}:${TAG} (PUSH=0, not pushed)"
fi
