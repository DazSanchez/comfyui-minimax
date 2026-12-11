#!/usr/bin/env python3
"""Convert a ComfyUI UI workflow (what the editor saves) to API format.

The endpoint only accepts API-format prompts, so this is the tool that turns a
workflow you edited in the UI into something you can POST. It needs a running
ComfyUI that has the same custom nodes installed as the worker, because the
node schemas come from that server's /object_info - the same data the editor
uses to lay widgets out.

    python3 tools/export_api.py ../workflows_ui/workflow_paste.json \
        --server http://127.0.0.1:18188 --out ../workflows_api/h3-image-edit.json --check

What it does beyond a mechanical rewrite:

  * drops nodes that only make sense in the editor (notes, previews, compare)
    and any node type the server does not know;
  * inlines a dropped primitive-text node's value into the input it fed, so
    the caption box becomes the conditioning node's `prompt` input;
  * prefers `widgets_values_named` when the editor saved it (unambiguous), and
    falls back to positional widget matching otherwise;
  * with --check, POSTs the result to /prompt and prints whatever the server
    rejects, so wiring mistakes surface here rather than on a paid GPU worker.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any

# Editor-only nodes: no outputs, or outputs nobody consumes.
DROP_TYPES = {
    "MarkdownNote",
    "Note",
    "PrimitiveStringMultiline",
    "PreviewAny",
    "PreviewImage",
    "ImageCompare",
}
# Primitive nodes whose value is inlined into the consumer input.
INLINE_TYPES = {"PrimitiveStringMultiline", "PrimitiveString", "PrimitiveInt", "PrimitiveFloat"}
# Widget names the editor writes that are not node inputs at all. The seed's
# control_after_generate is a frontend control, not a node input: ComfyUI's own
# "Save (API Format)" never writes it.
UI_ONLY_WIDGETS = {
    "divider",
    "PowerLoraLoaderHeaderWidget",
    "➕ Add Lora",
    "Add Lora",
    "control_after_generate",
}
# Upper-case type names that are always link inputs, never widgets.
LINK_TYPES = {
    "MODEL", "CLIP", "VAE", "IMAGE", "MASK", "LATENT", "CONDITIONING", "NOISE",
    "SAMPLER", "SIGMAS", "GUIDER", "AUDIO", "STRING", "INT", "FLOAT", "BOOLEAN",
}


def fetch_object_info(server: str) -> dict[str, Any]:
    with urllib.request.urlopen(f"{server.rstrip('/')}/object_info", timeout=120) as response:
        return json.loads(response.read())


def widget_names(info: dict[str, Any], linked: set[str]) -> list[str]:
    """Node inputs that are widgets, in the order the editor saves them."""
    names: list[str] = []
    for section in ("required", "optional"):
        for name, spec in (info.get("input", {}).get(section) or {}).items():
            if name in linked:
                continue
            spec_type = spec[0] if isinstance(spec, list) and spec else spec
            if isinstance(spec_type, str) and spec_type in LINK_TYPES and spec_type not in (
                "STRING", "INT", "FLOAT", "BOOLEAN",
            ):
                continue  # connection-only input, no widget slot
            names.append(name)
    return names


def convert(ui: dict[str, Any], object_info: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    nodes = {str(node["id"]): node for node in ui.get("nodes", [])}
    links = {link[0]: (str(link[1]), int(link[2])) for link in ui.get("links", [])}

    dropped: set[str] = set()
    for node_id, node in nodes.items():
        node_type = node.get("type", "")
        if node_type in DROP_TYPES or node_type not in object_info:
            dropped.add(node_id)
        elif node.get("mode") in (2, 4):
            print(f"warning: node {node_id} ({node_type}) is muted/bypassed; dropping it", file=sys.stderr)
            dropped.add(node_id)

    def resolve(link_id: Any) -> Any:
        """[origin_node, origin_slot] for a link, or a literal for an inlined primitive."""
        origin_id, origin_slot = links[link_id]
        if origin_id in dropped:
            origin = nodes[origin_id]
            if origin.get("type") in INLINE_TYPES:
                values = origin.get("widgets_values") or [""]
                return values[0] if values else ""
            return None  # dropped node with no inlinable value: leave the input unset
        return [origin_id, origin_slot]

    prompt: dict[str, Any] = {}
    for node_id, node in nodes.items():
        if node_id in dropped:
            continue
        node_type = node["type"]
        info = object_info[node_type]
        inputs: dict[str, Any] = {}

        linked = {entry["name"] for entry in node.get("inputs", []) if entry.get("link") is not None}
        for entry in node.get("inputs", []):
            if entry.get("link") is None:
                continue
            value = resolve(entry["link"])
            if value is not None:
                inputs[entry["name"]] = value

        named = node.get("widgets_values_named")
        if isinstance(named, dict):
            known = set()
            for section in ("required", "optional"):
                known.update((info.get("input", {}).get(section) or {}).keys())
            for name, value in named.items():
                if name in linked or name in UI_ONLY_WIDGETS or value is None and name not in known:
                    continue
                if isinstance(value, dict) and str(value.get("type", "")).endswith("Widget"):
                    continue
                if name not in known:
                    print(
                        f"warning: node {node_id} ({node_type}): widget {name!r} is not in the "
                        "server's schema for this node; keeping it anyway",
                        file=sys.stderr,
                    )
                inputs[name] = value
        else:
            values = node.get("widgets_values") or []
            for name, value in zip(widget_names(info, linked), values):
                inputs[name] = value

        prompt[node_id] = {
            "class_type": node_type,
            "inputs": inputs,
            "_meta": {"title": node.get("title") or node_type},
        }
    return prompt, sorted(dropped)


def check(server: str, prompt: dict[str, Any]) -> int:
    body = json.dumps({"prompt": prompt, "client_id": "export-api-check"}).encode()
    request = urllib.request.Request(
        f"{server.rstrip('/')}/prompt",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            print(f"accepted: {json.loads(response.read()).get('prompt_id')}")
            return 0
    except urllib.error.HTTPError as exc:
        payload = json.loads(exc.read() or b"{}")
        print(f"rejected with HTTP {exc.code}:", file=sys.stderr)
        print(json.dumps(payload, indent=2)[:4000], file=sys.stderr)
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("workflow", help="UI-format workflow JSON")
    parser.add_argument("--server", default="http://127.0.0.1:8188", help="running ComfyUI")
    parser.add_argument("--out", help="write the API prompt here (default: stdout)")
    parser.add_argument("--check", action="store_true", help="POST the result to /prompt and report rejections")
    args = parser.parse_args()

    with open(args.workflow, encoding="utf-8") as handle:
        ui = json.load(handle)
    prompt, dropped = convert(ui, fetch_object_info(args.server))
    print(f"converted {len(prompt)} nodes; dropped {len(dropped)} ({', '.join(dropped) or 'none'})", file=sys.stderr)

    rendered = json.dumps(prompt, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(rendered)
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        print(rendered)

    if args.check:
        return check(args.server, prompt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
