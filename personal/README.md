# Personal image: MiniMax H3 Image on 48 GB GPUs

`docker.io/hsanchez/comfyui-minimax-image` is a private, personal build of
`hearmeman/comfyui-minimax-template` for a 48 GB RunPod GPU (RTX 6000 Ada,
L40S). It boots the same ComfyUI + node set as the upstream release, with one
difference: the template repo is cloned from a **fork** that carries the
`small` swap profile, so the pod downloads the small builds instead of the
61 GB int8 bundle.

| | int8 (upstream default) | small (this image) |
|---|---|---|
| Diffusion model | `minimax_h3_image_pruned_int8_convrot` ~21 GB | `minimax_h3_image_pruned_w4a8` ~12.5 GB |
| Text encoder | `qwen3vl_32b_minimax_h3_int8_convrot` ~27 GB | `qwen3vl_32b_minimax_h3_nvfp4_awq` ~15.7 GB |
| Prompt enhancer | `Heretical-Qwen3.5-9B-fp8` ~12 GB | same file ~12 GB |
| Total download | ~61 GB | ~41 GB |

## Why an image is needed at all

The upstream image does not carry the template repo. Its entrypoint clones the
template from GitHub on every boot, and the runtime reads `template.json`
(swap groups), `src/models_registry.json` (model URLs) and `workflows/` from
that clone. `small` is a swap profile, so it has to exist in the template
that the pod clones. Without this image the pod would print
`unknown minimax_image_quant='small'; using default 'int8'` and download the
int8 bundle.

## Build

```bash
cd <repo root>
docker login
HUB_USER=hsanchez ./personal/build.sh
```

| Variable | Default | Meaning |
|---|---|---|
| `HUB_USER` | required | Docker Hub username |
| `TAG` | `v1` | image tag (`vN` also matches the runtime's RunPod promoter) |
| `FORK_REPO` | `$HUB_USER/comfyui-minimax` | GitHub `owner/repo` of the template fork |
| `FORK_BRANCH` | `hsanchez/image-low-resources` | branch of the fork to boot |
| `BASE_IMAGE` | `hearmeman/comfyui-minimax-template:v14` | what to build FROM |
| `PUSH` | `1` | `0` builds without pushing |

`build.sh` generates the image's entrypoint from `src/start_script.sh` with
only `TEMPLATE_URL` and `TEMPLATE_BRANCH` rewritten, and aborts if any other
line would change. The boot sequence can therefore never drift away from the
repo's own script.

## Publishing a template change

The pod re-clones the fork on every boot, so a template change needs **no
image rebuild**:

```bash
git push fork hsanchez/image-low-resources
# then restart the pod
```

## RunPod template

| Field | Value |
|---|---|
| Container image | `hsanchez/comfyui-minimax-image:v1` |
| GPU | RTX 6000 Ada 48 GB (167 GB RAM) or L40S 48 GB (94 GB RAM). **Not** A40 / RTX A6000: 50 GB of host RAM is not enough to hold the weights |
| Container disk | 100 GB (models stage in `/hf_stage` before the copy to the volume) |
| Volume | network volume, 100 GB (so a restart does not re-download) |
| Ports | 8188 HTTP (ComfyUI), 8190 HTTP (LoRA manager). Leave 8888 unpublished unless you want Jupyter |
| Environment | `download_minimax_image=true`, `download_minimax_h3=false`, `minimax_image_quant=small` |

Leave RunPod's **Global Networking** off: the template clone happens before
the runtime's DNS preflight, so a Global-Networking pod cannot boot.

`download_minimax_h3=true` at the same time pulls the video bundle too. The
runtime's swap map is keyed by file name globally, so the video workflows
would then point at the nvfp4 encoder as well, and both encoders land on disk
(+16 GB).

## Rollback

Point the template back at `hearmeman/comfyui-minimax-template:v14`. It has no
`small` profile, so it boots the int8 bundle (61 GB, needs a bigger card).

## Verifying a build

```bash
# the entrypoint points at the fork
docker run --rm --entrypoint grep hsanchez/comfyui-minimax-image:v1 -n "TEMPLATE_URL\|TEMPLATE_BRANCH" /start_script.sh

# the provisioner inside the image queues the small build and rewrites the loaders
docker run --rm --entrypoint bash hsanchez/comfyui-minimax-image:v1 -lc '
  rm -rf /tmp/wf /tmp/models && mkdir -p /tmp/wf /tmp/models
  download_minimax_image=true minimax_image_quant=small \
  python3 /comfyui-runtime/src/provisioner.py \
    --template /comfyui-minimax/template.json \
    --registry /comfyui-minimax/src/models_registry.json \
    --workflows-src /comfyui-minimax/workflows \
    --workflows-dst /tmp/wf --models-root /tmp/models --manifest /tmp/m.tsv
  cut -f2 /tmp/m.tsv'
```
