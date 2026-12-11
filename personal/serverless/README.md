# Serverless endpoint: MiniMax H3 Image Edit

One Runpod Serverless endpoint that runs the MiniMax H3 Image **Edit** workflow on
ComfyUI. You POST an API-format workflow plus a reference image and a caption; a GPU
worker runs it and returns links to the finished image in a private Backblaze B2
bucket. Nothing bills while the endpoint is idle.

| Piece | Value |
|---|---|
| Endpoint | `p85fxkixw0hzxq` (`minimax-h3-image`), queue type, workers 0-1 |
| Worker image | `docker.io/hsanchez/comfyui-minimax-serverless:v3` (public, no registry credential) |
| Base image | `hearmeman/comfyui-minimax-template:v15` (public, ComfyUI 0.45.0, CUDA 13) |
| Models | network volume `q9m96qqoo0` (40 GB, CA-MTL-1), 28 GB used |
| GPU | A40, pool `AMPERE_48` with `NVIDIA RTX A6000` excluded, CA-MTL-1, CUDA floor 13.0 |
| Output | Backblaze B2 bucket `hsanchez-comfyui` (`us-east-005`), presigned GET links |

The image is **public**, so the endpoint needs no registry credential. A private
image needs a Runpod registry credential whose token is still valid; an expired
one fails every worker with `IMAGE_AUTH_ERROR` and Runpod marks them unhealthy.

## The model set

The volume carries the **`small` swap profile**, which is what the original pod
deploy resolved to (`download_minimax_image=true`, `minimax_image_quant=small`):

| File | Folder | Size |
|---|---|---|
| `minimax_h3_image_pruned_w4a8.safetensors` | `diffusion_models` | 12.55 GB |
| `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | `text_encoders` | 15.69 GB |
| `ostris_h3_image_vae_fp16.safetensors` | `vae` | 1.17 GB |

The published workflow names the **int8** files (21 GB + 27 GB). Those do not fit a
48 GB card with 50 GB of host RAM, which is why the pod used the small builds.
`model_aliases.json` remaps the int8 filenames onto these, so a graph exported from
an int8 pod still runs here; `workflows_api/h3-image-edit.json` names the small files
directly, so nothing is remapped in the normal case.

The prompt enhancer (~12 GB) is **not** staged: this workflow takes the caption
ready-made and has no enhancer node.

## Job contract

```json
{
  "input": {
    "workflow": { "1": { "class_type": "UNETLoader", "inputs": { "unet_name": "..." } } },
    "images": { "photo.png": "<base64 or data URI>" },
    "overrides": {
      "11.references_json": "{\"references\":[{\"kind\":\"image\",\"file\":\"photo.png\"}]}",
      "15.prompt": "your enhanced caption"
    },
    "return_format": "url"
  }
}
```

- `workflow` (required): an API-format prompt - what ComfyUI's **Save (API Format)**
  writes. A `{"prompt": {...}}` wrapper is accepted too. The endpoint does not
  convert UI workflows; use `tools/export_api.py`.
- `images` (optional): files decoded into ComfyUI's input directory, which is where
  the reference-pack node looks for them. Plain file names only.
- `overrides` (optional): `"<node_id>.<input>": value`, applied on top of the posted
  graph. Everything after the first dot is the input name, so dynamic inputs such as
  `15.images.image_0` work.
- `return_format`: `url` (default when B2 is configured) or `base64`.

Response:

```json
{
  "images": [{
    "node_id": "19",
    "filename": "Edit_00001_.png",
    "mime": "image/png",
    "bytes": 7340032,
    "width": 2304, "height": 2304,
    "key": "jobs/<job-id>/Edit_00001_.png",
    "url": "https://s3.us-east-005.backblazeb2.com/...",
    "expires_in_seconds": 604800
  }],
  "prompt_id": "…",
  "job_id": "…",
  "seconds": 84.2
}
```

ComfyUI's validation and execution errors come back verbatim, with the failing node,
so a bad graph fails the job with a readable message instead of a timeout.

### Keys worth overriding on the shipped graph

| Override | Meaning |
|---|---|
| `15.prompt` | **The caption.** Empty in the shipped file - always send it. |
| `11.references_json` | The reference list: `{"references":[{"kind":"image","file":"photo.png"}]}`. Up to 9 images. |
| `8.resize_type.megapixels` | Output size in megapixels (default 4). |
| `12.noise_seed` | Seed. |
| `5.lora_1` | rgthree LoRA slot, off by default. |

`11.direction` is only used when `11.prompt_provider` is not `none`; the shipped
graph sets `none`, so no OpenRouter call and no key are needed.

## Calling it

```bash
ENDPOINT=YOUR_ENDPOINT_ID
KEY=YOUR_RUNPOD_API_KEY

jq -n --arg prompt "$(jq -c . personal/serverless/workflows_api/h3-image-edit.json)" \
      --arg caption "Change the background of <Picture 1> to a sunlit beach at golden hour." \
      --arg img "$(base64 -w0 photo.png)" '
{
  input: {
    workflow: ($prompt | fromjson),
    images: { "photo.png": $img },
    overrides: {
      "15.prompt": $caption,
      "11.references_json": "{\"references\":[{\"kind\":\"image\",\"file\":\"photo.png\"}]}"
    }
  }
}' > job.json

curl -s -X POST "https://api.runpod.ai/v2/${ENDPOINT}/runsync" \
  -H "Authorization: Bearer ${KEY}" \
  -H 'Content-Type: application/json' \
  --data @job.json
```

`/runsync` blocks until the job finishes (up to 30 s of polling by default - pass
`?wait=900`); `/run` returns immediately and you poll `/status/<job-id>`.

## Files

| File | What it is |
|---|---|
| `Dockerfile` | Handler venv on top of the template image; overrides CMD. |
| `start.sh` | Worker boot: checks the volume, writes `extra_model_paths.yaml`, starts ComfyUI on loopback, execs the handler. |
| `handler.py` | The job contract above, plus the B2 upload. |
| `model_aliases.json` | int8 filename → small filename remapping. |
| `workflows_api/h3-image-edit.json` | The API-format graph to POST. |
| `workflows_ui/` | The UI workflow it was converted from. Git-ignored on purpose. |
| `tools/export_api.py` | UI → API converter, validated against a running ComfyUI. |
| `build.sh` | Builds and pushes the worker image. |

Nothing under `workflows/`, `catalog.json` or `template.json` is touched, so the
repository's publishing rules are unaffected.

## Rebuilding

```bash
cd <repo root>
docker login
HUB_USER=hsanchez TAG=v3 PUSH=1 ./personal/serverless/build.sh
```

The endpoint carries the image directly (it has no template), so point it at the
new tag:

```bash
# through the Runpod MCP tools
update-endpoint  id=p85fxkixw0hzxq  body={"image": "docker.io/hsanchez/comfyui-minimax-serverless:v4"}
```

Changing the image does **not** restart a running worker: the old container keeps
serving jobs until its idle timeout expires (120 s). To be sure a job runs on the
new code, wait for the old worker to disappear (`list-endpoint-workers`) before
submitting.

## Re-exporting the workflow

The converter needs a ComfyUI with the same custom nodes as the worker (the node
schemas come from its `/object_info`):

```bash
docker run -d --name comfy-probe -p 18188:8188 --entrypoint /bin/bash \
  hearmeman/comfyui-minimax-template:v15 -c 'cd /ComfyUI && python3 main.py --listen 0.0.0.0 --port 8188 --cpu'

cd personal/serverless
python3 tools/export_api.py workflows_ui/workflow_paste.json \
  --server http://127.0.0.1:18188 --out workflows_api/h3-image-edit.json --check
```

`--check` POSTs the result to `/prompt` and prints whatever the server rejects. On a
machine with no models the only complaints should be the loader filenames.

## Staging the volume

The volume is filled once, from inside the data center, with a short-lived pod that
mounts it (CA-MTL-1 has no CPU pods, so a GPU pod is used for a few minutes):

```bash
hf download Comfy-Org/MiniMax-H3-Image diffusion_models/minimax_h3_image_pruned_w4a8.safetensors --local-dir /runpod-volume/models
hf download Comfy-Org/MiniMax-H3 text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors --local-dir /runpod-volume/models
hf download ostris/ostris_h3_image_vae ostris_h3_image_vae_fp16.safetensors --local-dir /runpod-volume/models/vae
rm -rf /runpod-volume/models/.cache
```

The volume can grow but never shrink: raise it with `update-network-volume` when you
add models, and never size it above what you need.

## Worker environment

| Variable | Value |
|---|---|
| `B2_ENDPOINT_URL` | `https://s3.us-east-005.backblazeb2.com` |
| `B2_REGION` | `us-east-005` |
| `B2_BUCKET` | `hsanchez-comfyui` |
| `B2_KEY_ID` | `{{ RUNPOD_SECRET_b2_key_id }}` |
| `B2_APPLICATION_KEY` | `{{ RUNPOD_SECRET_b2_application_key }}` |
| `B2_PREFIX` | `minimax-h3-image/jobs` — must start with the key's `namePrefix` |
| `B2_URL_TTL` | `604800` (optional, 7 days is Backblaze's maximum) |
| `WARMUP` | `1` to run the shipped graph once at worker start, so the first job does not pay the model load |

## Backblaze upload quirks

Backblaze's S3 API rejects two things botocore sends by default, and both look
the same from the worker: the connection is dropped mid-upload, surfacing as
`ssl.SSLEOFError: EOF occurred in violation of protocol` or a broken pipe.
`handler.py` avoids both:

- **`Expect: 100-continue`** on `PutObject` — B2 resets the connection. A
  `before-send.s3.PutObject` hook strips the header; it is not part of the
  signature, so removing it is safe.
- **`aws-chunked` bodies with a trailing CRC32 checksum** (botocore ≥ 1.36 sends
  these for every `PutObject`) — B2 does not accept the framing. The client sets
  `request_checksum_calculation="when_required"` to turn them off.

The body is also read into memory so the request gets a `Content-Length` instead
of chunked transfer encoding. Outputs are a few megabytes, so that is cheap.

If uploads start failing again, reproduce it without any credentials: a signed
`PUT` with dummy keys should come back as a clean `403 InvalidAccessKeyId`.
Anything that drops the connection is a request-shape problem, not a key problem.

### The key's name prefix

The B2 key is scoped to the bucket **and** to a name prefix (`minimax-h3-image`),
so every object the worker writes has to start with it. `B2_PREFIX` is set to
`minimax-h3-image/jobs` for that reason; objects land at
`minimax-h3-image/jobs/<job-id>/<file>`. Writing outside the prefix fails with
`AccessDenied: not entitled`, which reads like a permissions problem but is not.

## Costs

| Item | Cost |
|---|---|
| Network volume, 40 GB | billed hourly; CA-MTL-1 only offers the high-performance tier, so check the rate in the console |
| A40 worker | $1.22/hr while a worker runs, including its idle-timeout seconds; $0 when idle |
| B2 | effectively $0 (first 10 GB free, free egress up to 3× stored, free API calls) |

## Teardown

1. Delete the endpoint (workers scale to zero, so nothing is running).
2. Delete the network volume - **the models go with it**.
3. Delete the two Runpod secrets if you no longer want them.
4. The worker image on Docker Hub can stay; nothing bills for it.
