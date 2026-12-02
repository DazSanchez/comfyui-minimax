# MiniMax-H3 video with its own soundtrack, ComfyUI on RunPod

Created by HearmemanAI. Something not working, or a question about a workflow? Ask in
help-and-support on [my Discord](https://discord.gg/ZVWVhT43GW). That is the only place I do
support, and it is also where new releases are announced.

MiniMax-H3 generates the picture and a 32 kHz stereo soundtrack in one pass. Dialogue, room tone,
footsteps and score come out of the same generation, so there is no separate TTS or lip-sync step.
Clips are 768p, 4 to 15 seconds, at 24 fps.

## Before you deploy

Set all of this on the template before you click Deploy, not after.

Click Edit Template and open the environment variables tab. Set `download_minimax_h3` to true. It
is off by default, and a pod without it boots a working but empty ComfyUI, so the workflows open
with blank loader dropdowns and look broken. The full list is in the next section.

Give the pod a network volume of at least 110 GB for the default quantized models. 120 GB is
comfortable and leaves room for your outputs. Full bf16 is much larger: use at least 200 GB, or
220 GB to leave comfortable output space.

If you want your own CivitAI LoRAs or checkpoints on the pod, set `civitai_token` and the ID
variables below. The steps are
[written up on my Discord](https://discord.com/channels/1359855405613715495/1536707221788950708),
and in
[this article](https://civitai.red/articles/12333/how-to-use-hearmemans-civitai-downloader-when-deploying-a-runpod-template).

Then deploy. The first boot takes 10 to 30 minutes. ComfyUI comes up while the models are still
downloading, so you can look around before it finishes. Later deploys on the same network volume
are much faster.

FYI: this template is built for CUDA 13.0 and above.

## Environment variables

| Variable | Default | What it does |
|---|---|---|
| `download_minimax_h3` | false | Downloads the models and installs all fifteen workflows. Set it to true. |
| `download_minimax_image` | false | Downloads MiniMax H3 Image and installs two workflows for it, text to image and image edit, under `MiniMax H3 Image`. Follows `minimax_image_quant`. Works independently of `download_minimax_h3`. |
| `download_viggle_animate` | false | Downloads the pruned BF16 Viggle-Animate model, original full DMD LoRA, frozen conditioning, video VAE and RIFE 4.26 interpolation weights (`models/frame_interpolation`). No workflows ship for it, and this template does not install the Viggle node pack. Works independently of `download_minimax_h3`. |
| `minimax_quant` | int8 | Which build to download: int8, fp8, nvfp4, or bf16 (also accepted as false) for the full base. You can leave this alone. |
| `minimax_image_quant` | int8 | Which build to download for MiniMax H3 Image: int8, fp8, nvfp4, or bf16 (also accepted as false), or `small` for the w4a8 and nvfp4 pair. You can leave this alone. See below. |
| `LLM_KEY` | empty | Optional fallback when the OpenRouter API Key box is blank. I2V/T2V use OpenRouter Simple: box value, then `OPENROUTER_API_KEY`, then `LLM_KEY`. R2V keeps its Reference Pack key box. |
| `civitai_token` | empty | Your CivitAI API token |
| `CIVITAI_LORAS` | empty | Comma-separated CivitAI version IDs. They go to `models/loras`. |
| `CIVITAI_CHECKPOINTS` | empty | Comma-separated CivitAI version IDs. They go to `models/checkpoints`. |
| `HF_TOKEN` | empty | Optional. Raises your Hugging Face rate limit, which makes a first boot less likely to stall. |

About `minimax_quant`: the default int8 runs natively on every GPU RunPod rents and the workflows
are already set up for it. fp8 is native on 4090, L40, H100, H200 and RTX 50xx cards and emulated
on anything older, which makes it slower there. nvfp4 downloads the same files as fp8 and only
accelerates on RTX 50xx. Set `minimax_quant` to `bf16` (or the existing `false` value) to download
the full `minimax_h3_fl2va_bf16.safetensors` and `minimax_h3_ref2va_bf16.safetensors` diffusion models
instead. The text encoder, VAEs, and bundled Turbo LoRAs stay the same. Only the profile you ask for is downloaded and the workflows are pointed
at those files for you, so you never touch a dropdown.

The template also installs the
[MiniMax H3 Latent Upscaler nodes](https://github.com/LBH-123-AI/Comfyui_Minimax_h3_latent_Upscaler),
[RES4LYF](https://github.com/ClownsharkBatwing/RES4LYF), and the
[ComfyUI Nvidia VFX nodes](https://github.com/Comfy-Org/ComfyUI_Nvidia_VFX_Nodes)
(the pack previously published as Nvidia RTX Nodes). None of the shipped workflows use RES4LYF
or the Latent Upscaler nodes until you add them yourself (the upscaler's 3D fp16 weight is still
downloaded to `models/latent_upscale_models`). Five upscaling workflows are installed under
`MiniMax H3/Upscaling`. They enlarge the draft to 2K with RTX Super Resolution, refine it with the
Pika, Sharp and IC LoRAs using the draft as the reference, then finish with 1.5x RTX Super
Resolution and 2x RTX Frame Interpolation.

The same download also fetches Comfy-Org's int8 Sol video decoder,
`minimax_h3_sol_vae_int8_convrot.safetensors` (about 1.85 GB), into `models/vae`. The bundled
workflows stay on `minimax_h3_video_vae_fp16.safetensors`, because image-to-video and RefMod still
encode with that VAE. Select the Sol file in the VAE dropdown when you want the faster decoder.
The default turbo LoRAs are the Pika 8-step HD builds: FL2VA for T2V and I2V, Ref2VA for R2V. The
latest LightX2V 8-step builds (FL2V v1.2 and Ref2V v1.1) are also downloaded as manual options.

## MiniMax H3 Image

Set `download_minimax_image` to true to add MiniMax H3 Image, the still-image model in the H3
family. One checkpoint does both text to image and image editing. Two workflows land under
`MiniMax H3 Image` in the Workflows tab, Text to Image and Image Edit, laid out like the video ones.
Both include ComfyUI's optional local prompt enhancer (an abliterated Qwen3.5 9B,
`Heretical-Qwen3.5-9B-fp8.safetensors`) that needs no API key; turn it off
with the Prompt Enhancer (on/off) switch. The enhancer is the heretic-abliterated build of
Qwen3.5 9B, so it does not refuse explicit prompts: the caption it writes keeps the explicit
instructions you asked for instead of answering them with a refusal.
The edit workflow uses the MiniMax Image References Manager node: add
the picture you want to change first, it becomes `<Picture 1>`, and up to eight more pictures can
ride along as references. Both start at 4 megapixels, the low end of what this model handles well.

It follows `minimax_image_quant`, its own variable, so the image build is chosen independently of
the video one. int8, fp8 and nvfp4 all download
`minimax_h3_image_pruned_int8_convrot.safetensors` (about 21 GB), since there is no fp8 or nvfp4
build of this model. bf16 (or false) downloads the full `minimax_h3_image_pruned_bf16.safetensors`
(about 40 GB) instead. The text encoder is the same int8 Qwen3-VL file the video workflows use, so
it is downloaded once if you turn on both. The VAE is ostris's
`ostris_h3_image_vae_fp16.safetensors` (about 1.2 GB). On its own, the image download is about 61 GB
on int8 and 80 GB on bf16. With `download_minimax_h3` also on, add about 30 GB to the video sizes
above (about 49 GB on bf16).

### Hardware

Give the pod at least 48 GB of VRAM and 64 GB of system RAM for the image workflows. The int8
bundle is about 61 GB of models: a 21 GB diffusion model, a 27 GB Qwen3-VL-32B text encoder, a 12 GB
prompt enhancer and the VAE. Stay away from 48 GB cards that come with only 50 GB of system RAM,
such as the A40 and the RTX A6000: the weights do not fit in host RAM, so the pod runs out of
memory before the GPU does. An RTX 6000 Ada (48 GB, 167 GB RAM) or an L40S (48 GB, 94 GB RAM) is
enough; an A100 PCIe (80 GB) or an RTX PRO 6000 Blackwell (96 GB) leaves room to raise the output
size well past 4 megapixels.

### The small build: `minimax_image_quant=small`

On a 48 GB card, set `minimax_image_quant` to `small`. The pod then downloads the smaller builds
instead, about 41 GB of models in total:

| Role | File | Size |
|---|---|---|
| Diffusion model | `minimax_h3_image_pruned_w4a8.safetensors` | about 12.5 GB |
| Text encoder | `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | about 15.7 GB |

The prompt enhancer and the VAE are the same files as before. The loaders are pointed at the
downloaded files for you, so you never touch a dropdown. nvfp4 runs emulated on Ada and older
cards, which is slower than on a 50-series card, and w4a8 and nvfp4 are newer builds than int8, so
render one image and check it before you trust a batch.

`minimax_image_quant` is not one of the template's own environment variables, so add it yourself:
click Edit Template, open the environment variables tab, and add `minimax_image_quant` with the
value `small`.

The `small` profile swaps the image models. The text encoder swap is by file name, so it reaches the
video workflows too: with `download_minimax_h3` also on, the video workflows end up pointing at the
nvfp4 encoder as well, which is the same model in a smaller build. The int8 encoder is still
downloaded, because the video profile asks for it, so the pod carries both encoders and the
download grows by about 16 GB.

MiniMax H3 Image has its own license, which is different from MiniMax H3's: if your annual revenue
is above 1 million USD, or you offer it as a hosted service to others, you need written permission
from MiniMax first. Read the
[license](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/blob/main/LICENSE) before you use it
commercially.

## Once it is up

Click Connect, then open port 8188 for ComfyUI or port 8888 for JupyterLab. The boot log is at
`/workspace/comfyui.log`.

Open the Workflows tab in ComfyUI. Every workflow carries notes in the graph telling you what it
does and which settings matter, which is a better place to read than this page. The pod also writes
three notes into the top of that same list on first boot: Welcome, Adding Models, and
Troubleshooting. The Welcome note covers writing a prompt H3 responds to, which is most of the
difference between MiniMax's demo reels and a clip that comes out near-silent.

Six workflows can also run from BlockFlow Studio's Remote ComfyUI block, with the default int8
models: T2V Custom Prompt, I2V Custom Prompt, R2V Auto Prompt, and the Upscaling version of each.
Studio runs the versions built into the template, not edits you make in ComfyUI. Their labels live
in `.blockflow/`, not in the workflow files.

[My other templates](https://docs.google.com/spreadsheets/d/1NfbfZLzE9GIAD5B_y6xjK1IdW95c14oS1JuIG9QihL8/edit)
