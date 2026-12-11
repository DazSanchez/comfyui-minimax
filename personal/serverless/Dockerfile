# syntax=docker/dockerfile:1
# ============================================================================
# Serverless worker for the MiniMax H3 Image Edit workflow.
#
# Built FROM the published template image, which already carries ComfyUI
# 0.45.0, CUDA 13, torch, rgthree-comfy and ComfyUI-MiniMaxRefPack - every node
# the workflow resolves to. This layer adds only the Runpod handler, in its own
# virtualenv, and replaces the pod entrypoint with a serverless one.
#
# The models are NOT in this image. They live on a network volume mounted at
# /runpod-volume, so the image stays ~9 GB and model changes never need a
# rebuild.
#
# BUILD
#   cd <repo root>
#   HUB_USER=<docker-hub-user> ./personal/serverless/build.sh
# ============================================================================
ARG BASE_IMAGE=hearmeman/comfyui-minimax-template:v15
FROM ${BASE_IMAGE}

LABEL org.opencontainers.image.title="comfyui-minimax-serverless" \
      org.opencontainers.image.description="Runpod Serverless worker: MiniMax H3 Image Edit on ComfyUI" \
      org.opencontainers.image.source="https://github.com/DazSanchez/comfyui-minimax"

# The handler runs in its own venv so nothing here can disturb ComfyUI's
# environment - in particular the GPU onnxruntime the image asserts at build
# time (a plain `pip install` into /opt/venv after that layer is the documented
# way to shadow it). PIP_CONSTRAINT is the base image's torch pin; it is
# cleared here because this venv has no torch and the pin would only make
# pip's resolver work harder.
ENV PIP_CONSTRAINT=""
RUN python3 -m venv /opt/handler-venv \
    && /opt/handler-venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/handler-venv/bin/pip install --no-cache-dir \
        runpod==2.5.0 \
        boto3==1.44.23 \
        requests==2.34.2 \
        pillow==13.0.0
# Put the base image's torch pin back for everything that runs later.
ENV PIP_CONSTRAINT=/torch-constraint.txt

COPY handler.py          /opt/handler/handler.py
COPY start.sh            /opt/handler/start.sh
COPY model_aliases.json  /opt/handler/model_aliases.json
COPY workflows_api/      /opt/handler/workflows_api/
RUN chmod +x /opt/handler/start.sh

ENV COMFYUI_DIR=/ComfyUI \
    COMFY_HOST=127.0.0.1 \
    COMFY_PORT=8188 \
    MODEL_VOLUME=/runpod-volume

CMD ["/opt/handler/start.sh"]
