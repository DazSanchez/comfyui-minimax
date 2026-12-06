# Personal image: MiniMax H3 video, subject swap, on 80 GB+ GPUs

`docker.io/hsanchez/comfyui-minimax-video` is a private, personal build of
`hearmeman/comfyui-minimax-template` for an 80 GB+ RunPod GPU (A100 80 GB,
H100, H200, RTX PRO 6000). It boots the same ComfyUI + node set as the
upstream release, with one difference: the template repo is cloned from a
**fork branch** that carries the `download_minimax_h3_ref` flag and the
Subject Swap workflow.

The goal is one job: **replace a subject in a reference video using a photo of
the replacement subject.**

## Why an image is needed at all

The upstream image does not carry the template repo. Its entrypoint clones the
template from GitHub on every boot, and the runtime reads `template.json`
(flags and swap groups), `src/models_registry.json` (model URLs) and
`workflows/` from that clone. `download_minimax_h3_ref` and the Subject Swap
workflow only exist on `hsanchez/video` in the fork, so without this image the
pod would ignore the flag, provision nothing and boot a working but empty
ComfyUI.

## What the lean flag downloads

`download_minimax_h3_ref` installs one workflow and only the models it loads.
`download_minimax_h3` is untouched, so the full bundle is still one
environment variable away.

| File | Size |
|---|---|
| `minimax_h3_ref2va_pruned_int8_convrot.safetensors` | ~19 GB |
| `qwen3vl_32b_minimax_h3_int8_convrot.safetensors` | ~25 GB |
| `minimax_h3_video_vae_fp16.safetensors` | ~4 GB |
| `pika_h3_flex_turbo_8step_hd_ref2va.safetensors` | ~3.6 GB |
| `minimax_h3_audio_vae_fp32.safetensors` | ~0.6 GB |
| `taeh3.safetensors` | ~0.1 GB |
| **Total** | **~52 GB** (full flag: ~88 GB) |

`minimax_quant` still selects the build: `int8` (default), `fp8`, `nvfp4`,
`bf16`, or `false` (same as `bf16`). The lean flag's swap group deliberately
**shares** `minimax_quant` with the video group and carries only the `ref2va`
and `text_encoder` roles, so a quant can never put a second text encoder or a
second DiT on the volume.

The LightX2V ref2v turbo LoRA is **not** downloaded: no workflow references it.
It stays in `src/models_registry.json` and in the full flag's `extra_models`
as a manual dropdown alternative.

## Build

```bash
cd <repo root>
docker login
HUB_USER=hsanchez ./personal/video/build.sh
```

| Variable | Default | Meaning |
|---|---|---|
| `HUB_USER` | required | Docker Hub username |
| `TAG` | `v1` | image tag |
| `FORK_REPO` | `$HUB_USER/comfyui-minimax` | GitHub `owner/repo` of the template fork |
| `FORK_BRANCH` | `hsanchez/video` | branch of the fork to boot |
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
git push fork hsanchez/video
# then restart the pod
```

## RunPod template

| Field | Value |
|---|---|
| Container image | `hsanchez/comfyui-minimax-video:v1` |
| GPU | A100 80 GB, H100, H200 or RTX PRO 6000 |
| Container disk | 100 GB (models stage in `/hf_stage` before the copy to the volume) |
| Volume | network volume, 120 GB (so a restart does not re-download) |
| Ports | 8188 HTTP (ComfyUI), 8190 HTTP (LoRA manager) |
| Environment | `download_minimax_h3_ref=true`, `download_minimax_h3=false`, `download_minimax_image=false`, `minimax_quant=int8` |

Leave RunPod's **Global Networking** off: the template clone happens before
the runtime's DNS preflight, so a Global-Networking pod cannot boot.

## Using the workflow

Open `MiniMax H3/Subject Swap/MiniMax - Subject Swap - Custom Prompt.json`.

1. **Add the references in this order.** The tiles show the tag each asset
   gets.
   - the replacement **photo** → `<Picture 1>`
   - the **plate video** → `<Video 1>`, its soundtrack → `<Audio 1>`
2. **Write the prompt** in the reference pack's direction box, replacing every
   `{...}`. `prompt_provider` is `none`, so that text is sent to MiniMax H3
   verbatim: no API key, no external calls, nothing to leak.
3. **Queue it.** `job_type` is `replacement`, which does nothing while the
   provider is `none`; it keeps the graph correct if the provider is ever
   switched on.

Leave the Turbo LoRA, the sampler and the 8-step schedule alone.

### Writing the prompt with MiniMax

`personal/video/minimax-subject-swap-prompt-writer.md` is the standing
instruction file. Paste it into a MiniMax chat once (or drop it into MiniMax
Code's project instructions); after that, each job is just the plate video, the
photo, and one line saying what is swapped for what. It returns the finished
six-section prompt, which goes straight into the direction box.

That file is the authoritative copy. The `{...}` skeleton in the workflow's
direction box mirrors it; if you change one, change both.

## Rollback

Point the template back at `hearmeman/comfyui-minimax-template:v14` and set
`download_minimax_h3=true`. The upstream template has no
`download_minimax_h3_ref` flag, so it provisions the full ~88 GB bundle.

## Verifying a build

```bash
# the entrypoint points at the fork branch
docker run --rm --entrypoint grep hsanchez/comfyui-minimax-video:v1 \
  -n "TEMPLATE_URL\|TEMPLATE_BRANCH" /start_script.sh

# the provisioner inside the image queues the lean bundle and rewrites the loaders
docker run --rm --entrypoint bash hsanchez/comfyui-minimax-video:v1 -lc '
  rm -rf /tmp/wf /tmp/models && mkdir -p /tmp/wf /tmp/models
  download_minimax_h3_ref=true download_minimax_h3=false download_minimax_image=false \
  python3 /comfyui-runtime/src/provisioner.py \
    --template /comfyui-minimax/template.json \
    --registry /comfyui-minimax/src/models_registry.json \
    --workflows-src /comfyui-minimax/workflows \
    --workflows-dst /tmp/wf --models-root /tmp/models --manifest /tmp/m.tsv
  cut -f2 /tmp/m.tsv'
```

The second command must list six files and no `fl2va` model.
