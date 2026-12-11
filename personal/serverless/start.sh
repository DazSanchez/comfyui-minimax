#!/usr/bin/env bash
# ============================================================================
# Serverless worker boot.
#
#   1. check the network volume carries the models this endpoint runs
#   2. point ComfyUI at the volume through extra_model_paths.yaml
#   3. start ComfyUI on loopback (the handler talks to it over HTTP)
#   4. hand the process to the Runpod handler
#
# This deliberately does NOT use the template's pod boot path
# (src/start_script.sh -> comfyui-runtime/src/start.sh): that clones two repos,
# provisions models from Hugging Face and starts Jupyter. A serverless worker
# needs none of it - the node packs are baked into the image, the models are on
# the volume, and every second of boot is billed. ComfyUI itself is started from
# the same /ComfyUI tree the image already carries.
# ============================================================================
set -uo pipefail

COMFYUI_DIR="${COMFYUI_DIR:-/ComfyUI}"
COMFY_HOST="${COMFY_HOST:-127.0.0.1}"
COMFY_PORT="${COMFY_PORT:-8188}"
VOLUME="${MODEL_VOLUME:-/runpod-volume}"
MODELS_ROOT="$VOLUME/models"
HANDLER_DIR="${HANDLER_DIR:-/opt/handler}"
HANDLER_PYTHON="${HANDLER_PYTHON:-/opt/handler-venv/bin/python}"
COMFY_LOG="${COMFY_LOG:-/tmp/comfyui.log}"
COMFY_START_TIMEOUT="${COMFY_START_TIMEOUT:-900}"
# Same flag the template passes on a pod (template.json comfy_extra_args).
COMFY_EXTRA_ARGS="${COMFY_EXTRA_ARGS:---disable-dynamic-vram}"

# One "<subdir>/<file>" per line. Override to stage a different model set.
# These are the files the original pod deploy resolved to: the template's
# "small" swap profile (minimax_image_quant=small), 29.41 GB in total, which is
# what fits a 48 GB card with 50 GB of host RAM. The int8 bundle is 49 GB and
# does not.
REQUIRED_MODELS="${REQUIRED_MODELS:-
diffusion_models/minimax_h3_image_pruned_w4a8.safetensors
text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors
vae/ostris_h3_image_vae_fp16.safetensors
}"

echo "=== comfyui-minimax serverless worker ==="
echo "image:      $(cat /etc/os-release 2>/dev/null | sed -n 's/^PRETTY_NAME=//p' | tr -d '"')"
echo "volume:     $VOLUME"
echo "comfyui:    $COMFYUI_DIR on $COMFY_HOST:$COMFY_PORT"

# --- 1. the volume must be mounted and carry every model --------------------
if [ ! -d "$VOLUME" ]; then
    echo "FATAL: no network volume at $VOLUME." >&2
    echo "       Mount the model volume on the endpoint (it always lands at /runpod-volume)." >&2
    exit 1
fi

missing=""
while IFS= read -r entry; do
    [ -z "$entry" ] && continue
    if [ ! -s "$MODELS_ROOT/$entry" ]; then
        missing="$missing  $MODELS_ROOT/$entry\n"
    fi
done <<< "$REQUIRED_MODELS"

if [ -n "$missing" ]; then
    echo "FATAL: the model volume is missing files this endpoint needs:" >&2
    printf "$missing" >&2
    echo "       Volume contents:" >&2
    find "$MODELS_ROOT" -maxdepth 2 -type f -printf '  %p (%s bytes)\n' 2>/dev/null | head -40 >&2
    echo "       Stage them (see personal/serverless/README.md) or raise REQUIRED_MODELS' expectations." >&2
    exit 1
fi
echo "models:     all required files present"

# --- 2. extra_model_paths.yaml ---------------------------------------------
# Every declared directory must exist before launch or ComfyUI dies in
# prestartup, so create the empty ones too.
CATEGORIES=(
    diffusion_models unet text_encoders clip vae loras checkpoints
    clip_vision upscale_models embeddings controlnet
)
mkdir -p "$MODELS_ROOT" "$COMFYUI_DIR/input" "$COMFYUI_DIR/output"
{
    echo "minimax_volume:"
    echo "    base_path: $VOLUME"
    for category in "${CATEGORIES[@]}"; do
        mkdir -p "$MODELS_ROOT/$category"
        echo "    $category: models/$category"
    done
} > "$COMFYUI_DIR/extra_model_paths.yaml"

# libtcmalloc, as the pod boot does: it keeps the 49 GB model set from
# fragmenting host RAM on a 50 GB host.
TCMALLOC="$(ldconfig -p 2>/dev/null | grep -Po 'libtcmalloc.so.\d' | head -n 1 || true)"
if [ -n "$TCMALLOC" ]; then
    export LD_PRELOAD="$TCMALLOC"
fi

# --- 3. ComfyUI -------------------------------------------------------------
# shellcheck disable=SC2206  # COMFY_EXTRA_ARGS is a flag string, word splitting is intended
COMFY_ARGS=(--listen "$COMFY_HOST" --port "$COMFY_PORT"
            --extra-model-paths-config "$COMFYUI_DIR/extra_model_paths.yaml"
            $COMFY_EXTRA_ARGS)

echo "starting ComfyUI: python3 main.py ${COMFY_ARGS[*]}"
cd "$COMFYUI_DIR" || exit 1
: > "$COMFY_LOG"
nohup python3 main.py "${COMFY_ARGS[@]}" >> "$COMFY_LOG" 2>&1 &
COMFY_PID=$!

waited=0
until curl -sf -o /dev/null "http://$COMFY_HOST:$COMFY_PORT/system_stats"; do
    if ! kill -0 "$COMFY_PID" 2>/dev/null; then
        echo "FATAL: ComfyUI exited during start-up. Last log lines:" >&2
        tail -40 "$COMFY_LOG" >&2
        exit 1
    fi
    if [ "$waited" -ge "$COMFY_START_TIMEOUT" ]; then
        echo "FATAL: ComfyUI did not answer within ${COMFY_START_TIMEOUT}s. Last log lines:" >&2
        tail -40 "$COMFY_LOG" >&2
        exit 1
    fi
    sleep 2
    waited=$((waited + 2))
done
echo "comfyui:     ready after ${waited}s"

# --- 4. the handler ---------------------------------------------------------
exec "$HANDLER_PYTHON" -u "$HANDLER_DIR/handler.py"
