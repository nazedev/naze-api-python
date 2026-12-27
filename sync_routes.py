"""
Generate python/naze/_routes.py from npm/swagger-active.json so every endpoint
across all 30 categories resolves exact path, HTTP method, and media/multipart flags.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SPEC_PATH = ROOT.parent / "npm" / "swagger-active.json"
OUT_PATH = ROOT / "naze" / "_routes.py"


def _camel_to_snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    s2 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1)
    return re.sub(r"[^a-zA-Z0-9]+", "_", s2).strip("_").lower()


def main() -> None:
    spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    routes = {}

    for full_path, methods_map in sorted(spec.get("paths", {}).items()):
        parts = [p for p in full_path.strip("/").split("/") if p]
        if len(parts) < 2:
            continue
        category = parts[0].lower()
        rel_tokens = parts[1:]
        if any(t.startswith("{") and t.endswith("}") for t in rel_tokens):
            continue

        # Determine preferred HTTP method and requestBody capabilities
        has_get = "get" in methods_map
        has_post = "post" in methods_map
        post_op = methods_map.get("post") or {}
        req_content = (post_op.get("requestBody") or {}).get("content") or {}
        accepts_multipart = "multipart/form-data" in req_content
        accepts_json_body = "application/json" in req_content

        if has_post and (not has_get or accepts_multipart or accepts_json_body):
            default_method = "POST"
        else:
            default_method = "GET"

        entry = (full_path, default_method, accepts_multipart, accepts_json_body or has_post)

        # Register canonical snake_case key from relative path (e.g. aiart/image -> aiart_image)
        path_key = "_".join(re.sub(r"[^a-zA-Z0-9]+", "_", t).strip("_").lower() for t in rel_tokens)
        if path_key:
            routes.setdefault((category, path_key), entry)

        # Also register camelCase operationId converted to snake_case if distinct
        for op in methods_map.values():
            op_id = op.get("operationId")
            if op_id:
                op_key = _camel_to_snake(op_id)
                if op_key and not op_key.startswith("post_"):
                    routes.setdefault((category, op_key), entry)

    lines = [
        '"""',
        "Auto-generated route metadata table for Naze API Python SDK.",
        "Format: (category, method_name) -> (path, default_method, accepts_multipart, supports_post)",
        "Regenerate with: python sync_routes.py",
        '"""',
        "",
        "from typing import Dict, Tuple",
        "",
        'UPLOAD_SERVICES = frozenset({',
        '    "v1", "uguuse", "v2", "quax", "v3", "tmpfiles", "v4", "imgbb",',
        '    "v5", "github", "aceimg", "shz", "kappa", "pone", "leopard",',
        '    "uploadee", "top4top",',
        "})",
        "",
        "ROUTE_REGISTRY: Dict[Tuple[str, str], Tuple[str, str, bool, bool]] = {",
    ]
    for (cat, name), (path, method, mp, supports_post) in sorted(routes.items()):
        lines.append(f"    ({cat!r}, {name!r}): ({path!r}, {method!r}, {mp!r}, {supports_post!r}),")
    lines.append("}")
    lines.append("")

    OUT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Generated {OUT_PATH} with {len(routes)} route entries.")


if __name__ == "__main__":
    main()
