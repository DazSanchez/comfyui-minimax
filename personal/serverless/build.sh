#!/usr/bin/env bash
# ============================================================================
# Build and push the serverless worker image.
#
#   cd <repo root>
#   docker login                          # once
#   HUB_USER=<docker-hub-user> ./personal/serverless/build.sh
#
# Environment:
#   HUB_USER     Docker Hub username                          (required)
#   TAG          image tag                                   (default v1)
#   BASE_IMAGE   what to build FROM                           (default hearmeman/comfyui-minimax-template:v15)
#   PUSH         0 to build without pushing                   (default 1)
#
# The build context is this directory. workflows_ui/ (the UI workflow the
# endpoint was built from) is excluded by .dockerignore.
# ============================================================================
set -euo pipefail

cd "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

HUB_USER="${HUB_USER:?set HUB_USER to your Docker Hub username}"
IMAGE="docker.io/${HUB_USER}/comfyui-minimax-serverless"
TAG="${TAG:-v1}"
BASE_IMAGE="${BASE_IMAGE:-hearmeman/comfyui-minimax-template:v15}"
PUSH="${PUSH:-1}"

if [ ! -f workflows_api/h3-image-edit.json ]; then
    echo "FATAL: workflows_api/h3-image-edit.json is missing; the image ships it for the warm-up." >&2
    exit 1
fi

echo "Image:    ${IMAGE}:${TAG}"
echo "Base:     ${BASE_IMAGE}"
echo "Context:  $(pwd)"

docker build \
    --platform linux/amd64 \
    --build-arg BASE_IMAGE="${BASE_IMAGE}" \
    -f Dockerfile \
    -t "${IMAGE}:${TAG}" \
    .

if [ "$PUSH" = "1" ]; then
    docker push "${IMAGE}:${TAG}"
    echo "Pushed ${IMAGE}:${TAG}"
else
    echo "Built ${IMAGE}:${TAG} (PUSH=0, not pushed)"
fi
