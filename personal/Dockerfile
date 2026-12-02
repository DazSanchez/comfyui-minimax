# syntax=docker/dockerfile:1
# ============================================================================
# Personal image: MiniMax H3 Image with the "small" swap profile, for 48 GB
# RunPod GPUs (RTX 6000 Ada, L40S).
#
# WHY THIS IMAGE EXISTS
# The published template image does NOT carry the template repo. Its
# entrypoint (src/start_script.sh) clones the template repo from GitHub on
# every boot and hands it to the shared runtime, which reads template.json,
# src/models_registry.json and workflows/ from there. So an image built from
# this repo as-is would boot with UPSTREAM's template.json, which has no
# "small" profile: resolve_profile_key() then prints
#     warning: unknown minimax_image_quant='small'; using default 'int8'
# and quietly downloads the 57 GB int8 bundle, which does not fit a 48 GB
# card. The pod needs the template to come from the fork that carries the
# profile, so the only thing this image changes is WHERE the boot clones the
# template from.
#
# BASE IMAGE
# FROM the upstream published release rather than the shared base, so the
# baked node set and the onnxruntime-gpu layer are byte-identical to what
# hearmeman/comfyui-minimax-template:v14 ships (v14 = the base image's 28
# layers, unchanged, plus 6 more; 9.14 GB compressed). Nothing here re-clones
# a node pack, so the pack set cannot drift from the upstream release.
#
# Override BASE_IMAGE to build from the shared base instead
# (hearmeman/comfyui-base:cu130-comfy0.45.0-989d93d0-torch2.11.0). That
# path re-clones the node packs at their current HEADs, which upstream
# deliberately does on every rebuild; it also needs the node-clone and
# onnxruntime layers from this repo's own Dockerfile.
#
# BUILD
#   cd <repo root>
#   HUB_USER=<docker-hub-user> ./personal/build.sh
# The build context is personal/.build, which build.sh fills with an
# entrypoint derived from src/start_script.sh. Only TEMPLATE_URL and
# TEMPLATE_BRANCH differ from upstream's script, so the boot sequence can
# never drift away from the repo's own.
# ============================================================================
ARG BASE_IMAGE=hearmeman/comfyui-minimax-template:v14
FROM ${BASE_IMAGE}

ARG TEMPLATE_REPO
ARG TEMPLATE_BRANCH
LABEL org.opencontainers.image.title="comfyui-minimax-image" \
      org.opencontainers.image.description="MiniMax H3 Image, small (w4a8 + nvfp4) profile, for 48 GB GPUs" \
      org.opencontainers.image.source="https://github.com/DazSanchez/comfyui-minimax" \
      io.comfyui-minimax.template-repo="${TEMPLATE_REPO}" \
      io.comfyui-minimax.template-branch="${TEMPLATE_BRANCH}"

COPY start_script.sh /start_script.sh
RUN chmod +x /start_script.sh

CMD ["/start_script.sh"]
