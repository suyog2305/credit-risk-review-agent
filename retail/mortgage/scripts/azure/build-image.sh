#!/usr/bin/env bash
# Builds the container image and pushes it to a registry, then prints the name to pass
# to demo-up. Two options:
#   GitHub Container Registry (free for public images; the image holds no data or secrets):
#     docker login ghcr.io -u <github-user>      (use a GitHub token with write:packages)
#     scripts/azure/build-image.sh ghcr.io/<github-user>/mortgage-qc-agents:0.1
#   Azure Container Registry (small daily cost while it exists):
#     az acr build --registry <name> --image mortgage-qc-agents:0.1 .
set -euo pipefail
cd "$(dirname "$0")/../.."
IMAGE="${1:?Usage: build-image.sh <registry>/<name>:<tag>}"
docker build -t "$IMAGE" .
docker push "$IMAGE"
echo "Pushed $IMAGE. Make it public in GitHub (Packages > settings) if you used ghcr.io."
