#!/usr/bin/env python3
"""Runpod Serverless handler for the MiniMax H3 Image Edit workflow.

The worker boots ComfyUI once (see start.sh) and then this process takes jobs
from Runpod's queue. One job is:

    {
      "input": {
        "workflow": { "<node_id>": {"class_type": ..., "inputs": {...}}, ... },
        "images":   { "photo.png": "<base64 or data URI>" },
        "overrides": { "15.prompt": "the enhanced caption" },
        "return_format": "url"
      }
    }

`workflow` is an API-format prompt (what ComfyUI's "Save (API Format)" writes).
A `{"prompt": {...}}` wrapper is accepted too, so a payload can be forwarded
verbatim to ComfyUI's own /prompt endpoint.

Every image the graph saves is uploaded to a Backblaze B2 bucket and returned
as a presigned GET link; nothing large travels back through Runpod's job
response, which is capped at 10 MB on /run.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import boto3
import requests
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image
from runpod.serverless import start

# --- configuration ----------------------------------------------------------

COMFY_HOST = os.environ.get("COMFY_HOST", "127.0.0.1")
COMFY_PORT = os.environ.get("COMFY_PORT", "8188")
COMFY_URL = f"http://{COMFY_HOST}:{COMFY_PORT}"
COMFY_INPUT_DIR = Path(os.environ.get("COMFY_INPUT_DIR", "/ComfyUI/input"))
COMFY_OUTPUT_DIR = Path(os.environ.get("COMFY_OUTPUT_DIR", "/ComfyUI/output"))
COMFY_TEMP_DIR = Path(os.environ.get("COMFY_TEMP_DIR", "/ComfyUI/temp"))

# The endpoint's job timeout is 900 s. Give up a little earlier so the worker
# returns a readable error instead of being killed mid-upload.
JOB_TIMEOUT = float(os.environ.get("JOB_TIMEOUT_SECONDS", "840"))
POLL_INTERVAL = float(os.environ.get("POLL_INTERVAL_SECONDS", "1.0"))
HEARTBEAT_SECONDS = 30.0

HANDLER_DIR = Path(__file__).resolve().parent
ALIASES_FILE = Path(os.environ.get("MODEL_ALIASES_FILE", HANDLER_DIR / "model_aliases.json"))
WARMUP_WORKFLOW = HANDLER_DIR / "workflows_api" / "h3-image-edit.json"

# Inputs whose value is a model filename, and so may be remapped through
# model_aliases.json. Deliberately a whitelist: renaming an arbitrary string
# would be surprising.
MODEL_NAME_INPUTS = ("unet_name", "clip_name", "vae_name", "ckpt_name")

B2_ENDPOINT_URL = os.environ.get("B2_ENDPOINT_URL", "")
B2_REGION = os.environ.get("B2_REGION", "")
B2_BUCKET = os.environ.get("B2_BUCKET", "")
B2_KEY_ID = os.environ.get("B2_KEY_ID", "")
B2_APPLICATION_KEY = os.environ.get("B2_APPLICATION_KEY", "")
B2_PREFIX = os.environ.get("B2_PREFIX", "jobs").strip("/")
# Backblaze caps presigned link lifetime at 7 days.
B2_URL_TTL = max(1, min(int(os.environ.get("B2_URL_TTL", "604800")), 604800))

B2_CONFIGURED = all([B2_ENDPOINT_URL, B2_REGION, B2_BUCKET, B2_KEY_ID, B2_APPLICATION_KEY])

MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
}


class JobError(RuntimeError):
    """A job that failed for a reason the caller can act on."""


def log(message: str) -> None:
    print(f"[handler] {message}", flush=True)


# --- workflow preparation ---------------------------------------------------


def extract_prompt(workflow: Any) -> dict[str, Any]:
    """Accept a bare API prompt or a {"prompt": {...}} envelope."""
    if isinstance(workflow, dict) and isinstance(workflow.get("prompt"), dict):
        workflow = workflow["prompt"]
    if not isinstance(workflow, dict) or not workflow:
        raise JobError("input.workflow must be a non-empty API-format object")
    for node_id, node in workflow.items():
        if not isinstance(node, dict) or "class_type" not in node:
            raise JobError(
                f"input.workflow node {node_id!r} is not an API-format node "
                "(missing class_type). Post the output of ComfyUI's "
                "'Save (API Format)', not the UI workflow."
            )
        node.setdefault("inputs", {})
    return workflow


def apply_overrides(prompt: dict[str, Any], overrides: Any) -> None:
    """Apply "<node_id>.<input>": value pairs on top of the posted graph."""
    if not overrides:
        return
    if not isinstance(overrides, dict):
        raise JobError("input.overrides must be an object of '<node_id>.<input>': value")
    for key, value in overrides.items():
        node_id, _, input_name = str(key).partition(".")
        if not input_name:
            raise JobError(f"override {key!r} must look like '<node_id>.<input>'")
        if node_id not in prompt:
            raise JobError(
                f"override {key!r} targets node {node_id!r}, which is not in the workflow "
                f"(nodes present: {', '.join(sorted(prompt))})"
            )
        # Everything after the first dot is the input name: dynamic inputs such
        # as images.image_0 carry a dot of their own.
        prompt[node_id]["inputs"][input_name] = value


def apply_model_aliases(prompt: dict[str, Any]) -> None:
    """Rename model files the volume does not carry to the ones it does."""
    if not ALIASES_FILE.is_file():
        return
    try:
        aliases = json.loads(ALIASES_FILE.read_text()).get("aliases") or {}
    except (OSError, ValueError) as exc:
        log(f"ignoring unreadable {ALIASES_FILE}: {exc}")
        return
    if not aliases:
        return
    for node_id, node in prompt.items():
        inputs = node.get("inputs") or {}
        for name in MODEL_NAME_INPUTS:
            value = inputs.get(name)
            if isinstance(value, str) and value in aliases:
                inputs[name] = aliases[value]
                log(f"node {node_id}: {name} {value} -> {aliases[value]}")


def write_input_images(images: Any) -> list[str]:
    """Decode base64 payloads into ComfyUI's input directory."""
    if not images:
        return []
    if not isinstance(images, dict):
        raise JobError("input.images must be an object of filename: base64 payload")
    COMFY_INPUT_DIR.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, payload in images.items():
        safe_name = Path(str(name)).name
        if not safe_name or safe_name in (".", "..") or safe_name != str(name).strip():
            raise JobError(f"input.images filename {name!r} must be a plain file name")
        if not isinstance(payload, str):
            raise JobError(f"input.images[{name!r}] must be a base64 string")
        encoded = payload.split(",", 1)[1] if payload.startswith("data:") else payload
        try:
            blob = base64.b64decode(encoded, validate=False)
        except (ValueError, TypeError) as exc:
            raise JobError(f"input.images[{name!r}] is not valid base64: {exc}") from exc
        if not blob:
            raise JobError(f"input.images[{name!r}] decoded to zero bytes")
        (COMFY_INPUT_DIR / safe_name).write_bytes(blob)
        written.append(safe_name)
        log(f"wrote input image {safe_name} ({len(blob)} bytes)")
    return written


# --- ComfyUI ----------------------------------------------------------------


def _describe_node_errors(payload: dict[str, Any]) -> str:
    lines: list[str] = []
    top = payload.get("error")
    if isinstance(top, dict):
        detail = top.get("details") or top.get("message") or ""
        lines.append(f"  {top.get('type', 'error')}: {top.get('message', '')} {detail}".rstrip())
    for node_id, node_error in (payload.get("node_errors") or {}).items():
        class_type = node_error.get("class_type", "?")
        for err in node_error.get("errors", []):
            detail = err.get("details") or ""
            lines.append(
                f"  node {node_id} ({class_type}): {err.get('message', '')} {detail}".rstrip()
            )
    return "\n".join(lines) or "  (ComfyUI returned no detail)"


def queue_prompt(prompt: dict[str, Any], client_id: str) -> str:
    try:
        response = requests.post(
            f"{COMFY_URL}/prompt",
            json={"prompt": prompt, "client_id": client_id},
            timeout=120,
        )
    except requests.RequestException as exc:
        raise JobError(f"could not reach ComfyUI at {COMFY_URL}: {exc}") from exc

    try:
        payload = response.json()
    except ValueError:
        payload = {"error": {"type": "http", "message": response.text[:2000]}}

    if response.status_code != 200 or "prompt_id" not in payload:
        raise JobError(
            "ComfyUI rejected the workflow:\n" + _describe_node_errors(payload)
        )
    return str(payload["prompt_id"])


def _execution_error(entry: dict[str, Any]) -> str:
    messages = (entry.get("status") or {}).get("messages") or []
    lines = []
    for kind, data in messages:
        if kind == "execution_error":
            lines.append(
                "  node {node_id} ({node_type}): {exception_type}: {exception_message}".format(
                    node_id=data.get("node_id"),
                    node_type=data.get("node_type"),
                    exception_type=data.get("exception_type"),
                    exception_message=data.get("exception_message"),
                )
            )
            traceback = (data.get("traceback") or [])
            if traceback:
                lines.append("  " + "".join(traceback[-6:]).rstrip().replace("\n", "\n  "))
        elif kind == "execution_interrupted":
            lines.append(f"  execution interrupted at node {data.get('node_id')}")
    return "\n".join(lines) or "  (ComfyUI reported an error with no detail)"


def wait_for_prompt(prompt_id: str, deadline: float) -> dict[str, Any]:
    """Poll ComfyUI's history until the prompt finishes or fails."""
    last_heartbeat = time.time()
    while True:
        try:
            response = requests.get(f"{COMFY_URL}/history/{prompt_id}", timeout=60)
            response.raise_for_status()
            history = response.json() or {}
        except requests.RequestException as exc:
            if time.time() > deadline:
                raise JobError(f"lost contact with ComfyUI while waiting: {exc}") from exc
            time.sleep(POLL_INTERVAL)
            continue

        entry = history.get(prompt_id)
        if entry:
            status = (entry.get("status") or {}).get("status_str")
            if status == "error":
                raise JobError("ComfyUI failed while running the workflow:\n" + _execution_error(entry))
            return entry

        now = time.time()
        if now > deadline:
            raise JobError(
                f"the workflow did not finish within {JOB_TIMEOUT:.0f}s "
                "(cold model load plus sampling can be slow; raise the endpoint's job timeout)"
            )
        if now - last_heartbeat >= HEARTBEAT_SECONDS:
            log(f"still running after {now - (deadline - JOB_TIMEOUT):.0f}s")
            last_heartbeat = now
        time.sleep(POLL_INTERVAL)


def collect_outputs(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten the history entry's outputs into on-disk files."""
    files: list[dict[str, Any]] = []
    for node_id, node_output in (entry.get("outputs") or {}).items():
        for key in ("images", "gifs", "videos"):
            for item in node_output.get(key) or []:
                filename = item.get("filename")
                if not filename:
                    continue
                subfolder = item.get("subfolder") or ""
                root = COMFY_TEMP_DIR if item.get("type") == "temp" else COMFY_OUTPUT_DIR
                path = (root / subfolder / Path(filename).name).resolve()
                if not path.is_file():
                    log(f"node {node_id}: {path} is missing, skipping")
                    continue
                files.append({"node_id": str(node_id), "filename": Path(filename).name, "path": path})
    if not files:
        raise JobError(
            "the workflow finished but saved no images. Check that the graph has a "
            "SaveImage (or PreviewImage) node and that it is not muted."
        )
    return files


# --- Backblaze B2 -----------------------------------------------------------


def b2_client():
    if not B2_CONFIGURED:
        return None
    client = boto3.client(
        "s3",
        endpoint_url=B2_ENDPOINT_URL,
        region_name=B2_REGION,
        aws_access_key_id=B2_KEY_ID,
        aws_secret_access_key=B2_APPLICATION_KEY,
        # Backblaze needs Signature V4 and an explicit region; path-style keeps
        # the presigned host identical to the endpoint the key was issued for.
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"max_attempts": 3, "mode": "standard"},
            # botocore >= 1.36 wraps every PutObject body in `aws-chunked` with
            # a trailing CRC32 checksum by default. Backblaze's S3 API does not
            # accept that framing and drops the TLS connection mid-upload.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )

    def drop_expect_header(request, **kwargs):
        # botocore adds `Expect: 100-continue` to PutObject. Backblaze answers
        # that by resetting the connection, which surfaces as a broken pipe or
        # `ssl.SSLEOFError: EOF occurred in violation of protocol`. The header
        # is not part of the signature, so removing it is safe.
        request.headers.pop("Expect", None)

    client.meta.events.register("before-send.s3.PutObject", drop_expect_header)
    return client


def upload_to_b2(client, key: str, path: Path, mime: str) -> str:
    """PUT the object, then presign a GET link for it.

    The body is read into memory on purpose: handing botocore a file object
    makes it stream with `Transfer-Encoding: chunked`, which Backblaze also
    rejects. A bytes body gives the request a Content-Length, and outputs are
    only a few megabytes, so the copy is cheap.
    """
    body = path.read_bytes()
    try:
        client.put_object(
            Bucket=B2_BUCKET,
            Key=key,
            Body=body,
            ContentLength=len(body),
            ContentType=mime,
        )
        return client.generate_presigned_url(
            "get_object",
            Params={"Bucket": B2_BUCKET, "Key": key},
            ExpiresIn=B2_URL_TTL,
        )
    except (BotoCoreError, ClientError) as exc:
        raise JobError(f"upload to B2 bucket {B2_BUCKET!r} failed: {exc}") from exc


def describe_image(path: Path) -> dict[str, Any]:
    mime = MIME_BY_SUFFIX.get(path.suffix.lower(), "application/octet-stream")
    info: dict[str, Any] = {"mime": mime, "bytes": path.stat().st_size}
    try:
        with Image.open(path) as image:
            info["width"], info["height"] = image.size
    except Exception:  # noqa: BLE001 - a non-image output is not an error here
        pass
    return info


# --- the job ----------------------------------------------------------------


def handler(job: dict[str, Any]) -> dict[str, Any]:
    started = time.time()
    deadline = started + JOB_TIMEOUT
    job_id = str(job.get("id") or uuid.uuid4().hex)
    job_input = job.get("input") or {}
    if not isinstance(job_input, dict):
        raise JobError("input must be an object")

    if "workflow" not in job_input:
        raise JobError("input.workflow is required (an API-format ComfyUI prompt)")

    prompt = extract_prompt(job_input["workflow"])
    apply_overrides(prompt, job_input.get("overrides"))
    apply_model_aliases(prompt)
    write_input_images(job_input.get("images"))

    return_format = str(job_input.get("return_format") or ("url" if B2_CONFIGURED else "base64")).lower()
    if return_format not in ("url", "base64"):
        raise JobError("input.return_format must be 'url' or 'base64'")
    client = b2_client()
    if return_format == "url" and client is None:
        raise JobError(
            "return_format 'url' needs B2_ENDPOINT_URL, B2_REGION, B2_BUCKET, B2_KEY_ID and "
            "B2_APPLICATION_KEY on the worker; use return_format 'base64' instead"
        )

    prompt_id = queue_prompt(prompt, client_id=uuid.uuid4().hex)
    log(f"queued prompt {prompt_id} for job {job_id} ({len(prompt)} nodes)")
    entry = wait_for_prompt(prompt_id, deadline)
    files = collect_outputs(entry)

    images = []
    for item in files:
        path: Path = item["path"]
        result = {"node_id": item["node_id"], "filename": item["filename"], **describe_image(path)}
        if return_format == "url":
            key = f"{B2_PREFIX}/{job_id}/{item['filename']}" if B2_PREFIX else f"{job_id}/{item['filename']}"
            result["key"] = key
            result["url"] = upload_to_b2(client, key, path, result["mime"])
            result["expires_in_seconds"] = B2_URL_TTL
        else:
            result["data"] = base64.b64encode(path.read_bytes()).decode("ascii")
        images.append(result)
        log(f"node {item['node_id']}: {item['filename']} ({result['bytes']} bytes) -> {return_format}")

    return {
        "images": images,
        "prompt_id": prompt_id,
        "job_id": job_id,
        "seconds": round(time.time() - started, 1),
    }


def warm_up() -> None:
    """Optionally run the shipped graph once so the first real job is fast.

    ComfyUI loads models on first use, so a cold worker otherwise spends the
    first minutes of the first job reading 49 GB off the network volume. Off by
    default (WARMUP=1 turns it on): it costs worker start-up time and GPU
    seconds, and it fails loudly if the shipped graph does not run.
    """
    if os.environ.get("WARMUP", "0") != "1" or not WARMUP_WORKFLOW.is_file():
        return
    log("WARMUP=1: running the shipped workflow once to load the models")
    try:
        graph = json.loads(WARMUP_WORKFLOW.read_text())
        prompt = extract_prompt(graph)
        prompt["8"]["inputs"]["resize_type.megapixels"] = 0.25
        prompt["15"]["inputs"]["prompt"] = "warm-up"
        prompt["11"]["inputs"]["references_json"] = json.dumps(
            {"references": [{"kind": "image", "file": "warmup.png"}]}
        )
        from io import BytesIO

        buffer = BytesIO()
        Image.new("RGB", (256, 256), (128, 128, 128)).save(buffer, format="PNG")
        write_input_images({"warmup.png": base64.b64encode(buffer.getvalue()).decode("ascii")})
        prompt_id = queue_prompt(prompt, client_id=uuid.uuid4().hex)
        wait_for_prompt(prompt_id, time.time() + JOB_TIMEOUT)
        log("warm-up finished, models are loaded")
    except Exception as exc:  # noqa: BLE001 - never block the worker on a warm-up
        log(f"warm-up failed, continuing without it: {exc}")


def wait_for_comfyui(timeout: float = 900.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if requests.get(f"{COMFY_URL}/system_stats", timeout=5).ok:
                return
        except requests.RequestException:
            pass
        time.sleep(2)
    raise SystemExit(f"ComfyUI did not answer at {COMFY_URL} within {timeout:.0f}s")


if __name__ == "__main__":
    wait_for_comfyui()
    warm_up()
    log(f"worker ready: ComfyUI at {COMFY_URL}, B2 {'configured' if B2_CONFIGURED else 'not configured'}")
    start({"handler": handler})
