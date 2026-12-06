# syntax=docker/dockerfile:1
# ============================================================================
# Personal image: MiniMax H3 video, reference-only lean bundle, for 80 GB+
# RunPod GPUs (A100 80 GB, H100, H200, RTX PRO 6000).
#
# WHY THIS IMAGE EXISTS
# The published template image does NOT carry the template repo. Its
# entrypoint (src/start_script.sh) clones the template repo from GitHub on
# every boot and hands it to the shared runtime, which reads template.json,
# src/models_registry.json and workflows/ from there. So an image built from
# this repo as-is would boot with UPSTREAM's template.json, which has no
# `download_minimax_h3_ref` flag and no Subject Swap workflow: the flag would
# be ignored, nothing would be provisioned, and the pod would boot a working
# but empty ComfyUI. The pod needs the template to come from the fork branch
# that carries them, so the only thing this image changes is WHERE the boot
# clones the template from.
#
# BASE IMAGE
# FROM the upstream published release rather than the shared base, so the
# baked node set and the onnxruntime-gpu layer are byte-identical to what
# hearmeman/comfyui-minimax-template:v14 ships. Nothing here re-clones a node
# pack, so the pack set cannot drift from the upstream release.
#
# Override BASE_IMAGE to build from the shared base instead
# (hearmeman/comfyui-base:cu130-comfy0.45.0-989d93d0-torch2.11.0). That path
# re-clones the node packs at their current HEADs, which upstream deliberately
# does on every rebuild; it also needs the node-clone and onnxruntime layers
# from this repo's own Dockerfile.
#
# BUILD
#   cd <repo root>
#   HUB_USER=<docker-hub-user> ./personal/video/build.sh
# The build context is personal/video/.build, which build.sh fills with an
# entrypoint derived from src/start_script.sh. Only TEMPLATE_URL and
# TEMPLATE_BRANCH differ from upstream's script, so the boot sequence can
# never drift away from the repo's own.
# ============================================================================
ARG BASE_IMAGE=hearmeman/comfyui-minimax-template:v14
FROM ${BASE_IMAGE}

ARG TEMPLATE_REPO
ARG TEMPLATE_BRANCH
LABEL org.opencontainers.image.title="comfyui-minimax-video" \
      org.opencontainers.image.description="MiniMax H3 video, reference-only lean bundle (subject swap), for 80 GB+ GPUs" \
      org.opencontainers.image.source="https://github.com/DazSanchez/comfyui-minimax" \
      io.comfyui-minimax.template-repo="${TEMPLATE_REPO}" \
      io.comfyui-minimax.template-branch="${TEMPLATE_BRANCH}"

COPY start_script.sh /start_script.sh
RUN chmod +x /start_script.sh

CMD ["/start_script.sh"]
