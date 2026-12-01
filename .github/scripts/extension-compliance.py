#!/usr/bin/env python3
"""Check Stall extension compliance against template guardrails."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

TEMPLATE_LOCKED_FILES = (
    "stall.config.ts",
    "stall.build.ts",
    "stall.types.ts",
)

TYPES_FILE = "src/endpoints.gen.d.ts"

MAX_TARGET_BYTES = 100 * 1024
MAX_HARD_BYTES = 500 * 1024

ALLOWED_PACKAGE_NAMES = {
    "@types/bun",
    "@use-stall/icons",
    "@use-stall/types",
    "@use-stall/ui",
    "chokidar",
    "framer-motion",
    "react",
    "react-dom",
    "react-router-dom",
    "sonner",
    "typescript",
    "uuid",
    "zustand",
}


HOST_MODULES = {
    "@use-stall/host",
    "@use-stall/icons",
    "@use-stall/types",
    "@use-stall/ui",
    "framer-motion",
    "react",
    "react-dom",
    "react/jsx-runtime",
    "react/jsx-dev-runtime",
    "react-router-dom",
    "sonner",
    "zustand",
    "zustand/middleware",
}

BUNDLED_MODULES = {"uuid"}

RESERVED_IDS = {"system"}

WIDGET_ID = re.compile(r"^[a-z0-9-]+$")
WIDGET_TYPES = {"action", "value"}
CLICK_TYPES = {"none", "navigate", "function"}

APP_LOADER = Path(__file__).with_name("extension-app.ts")
ICONS_DTS = Path("node_modules/@use-stall/icons/dist/index.d.ts")
USERS_DTS = Path("node_modules/@use-stall/types/src/users.d.ts")

SCOPES = {
    "locations",
    "catalog",
    "products",
    "variants",
    "categories",
    "collections",
    "inventory",
    "customers",
    "orders",
    "refunds",
    "payments",
    "payment_methods",
    "fulfillments",
    "fulfillment_methods",
    "taxes",
    "sales_channels",
    "register_sessions",
    "reports",
}

BANNED_PATTERNS = {
    "window": r"\bwindow\s*[.\[)]",
    "globalThis": r"\bglobalThis\b",
    "self": r"(?<![\w.$])self\s*\.",
    "document.cookie": r"\bdocument\s*\.\s*cookie\b",
    "localStorage": r"\blocalStorage\b",
    "sessionStorage": r"\bsessionStorage\b",
    "indexedDB": r"\bindexedDB\b",
    "fetch": r"(?<![\w.$])fetch\s*\(",
    "XMLHttpRequest": r"\bXMLHttpRequest\b",
    "WebSocket": r"\bWebSocket\b",
    "EventSource": r"\bEventSource\b",
    "sendBeacon": r"\bsendBeacon\b",
    "importScripts": r"\bimportScripts\b",
    "Worker": r"\bnew\s+(Shared)?Worker\b",
    "eval": r"(?<![\w.$])eval\s*\(",
    "Function constructor": r"\bnew\s+Function\b|(?<![\w.$])Function\s*\(",
    "dynamic import": r"(?<![\w.$])import\s*\(",
    "setTimeout string": r"\bset(Timeout|Interval)\s*\(\s*['\"`]",
}

IMPORT_PATTERN = re.compile(
    r"""(?:import|export)\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]"""
)

SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs"}


ENDPOINT_KEY = re.compile(r"^[a-z0-9-]+$")
ENDPOINT_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
WRITE_METHODS = {"POST", "PUT", "PATCH"}
ENDPOINT_PATH = re.compile(
    r"^(?!.*/\.{1,2}(/|$))/([A-Za-z0-9._~-]+|:[a-z_][a-z0-9_]*)?(/([A-Za-z0-9._~-]+|:[a-z_][a-z0-9_]*))*$"
)
PRIVATE_HOSTS = (re.compile(r"^localhost$", re.I), re.compile(r"\.(localhost|local|internal)$", re.I))
IPV4 = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
SCHEMA_PARTS = ("params", "query", "body", "response")
ENDPOINT_CALL = re.compile(
    r"""endpoints\s*(?:\.\s*([A-Za-z0-9_$]+)|\[\s*["']([^"']+)["']\s*\])\s*\.\s*(get|post|put|patch|delete)\s*(?:<[^>]*>)?\s*\(\s*(["'`])((?:(?!\4).)*)\4""",
    re.S,
)


def public_https(value: str) -> bool:
    try:
        url = urlparse(value)
        port = url.port
    except ValueError:
        return False
    host = url.hostname or ""
    return (
        url.scheme == "https"
        and not url.query
        and not url.fragment
        and not url.username
        and not url.password
        and port is None
        and "." in host
        and not IPV4.match(host)
        and ":" not in host
        and not any(pattern.search(host) for pattern in PRIVATE_HOSTS)
    )


def pointer_at(document, pointer: str, ref: str):
    node = document
    for part in [part for part in pointer.split("/") if part]:
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            raise ValueError(f"$ref '{ref}' points to nothing")
    return node


def resolve_refs(value, base: Path, root: Path, seen: tuple = (), doc: tuple | None = None):
    if isinstance(value, list):
        return [resolve_refs(item, base, root, seen, doc) for item in value]
    if not isinstance(value, dict):
        return value
    ref = value.get("$ref")
    if isinstance(ref, str) and ref.startswith("#") and doc is not None:
        key = (doc[0], ref[1:])
        if key in seen:
            raise ValueError(f"$ref '{ref}' in {doc[0].name} is recursive")
        return resolve_refs(pointer_at(doc[1], ref[1:], ref), base, root, seen + (key,), doc)
    if isinstance(ref, str) and not ref.startswith("#"):
        path, _, fragment = ref.partition("#")
        target = (base / path).resolve()
        if root not in target.parents or target.suffix != ".json":
            raise ValueError(f"$ref '{ref}' must point to a .json file inside src")
        key = (target, fragment)
        if key in seen:
            raise ValueError(f"$ref '{ref}' is circular")
        if not target.exists():
            raise ValueError(f"$ref '{ref}' doesn't exist")
        loaded = json.loads(target.read_text(encoding="utf-8"))
        node = pointer_at(loaded, fragment, ref)
        return resolve_refs(node, target.parent, root, seen + (key,), (target, loaded))
    return {
        key: resolve_refs(item, base, root, seen, doc)
        for key, item in value.items()
        if doc is None or key not in ("$defs", "definitions")
    }


def resolved_endpoints(extension_root: Path) -> dict:
    src = (extension_root / "src").resolve()
    manifest = json.loads((src / "extension.json").read_text(encoding="utf-8"))
    return resolve_refs(manifest.get("endpoints", {}) or {}, src, src)


def open_paths(schema, at: str = "") -> list[str]:
    if not isinstance(schema, dict) or not schema:
        return []
    here = at or "/"
    ref = schema.get("$ref")
    if isinstance(ref, str) and not ref.startswith("#"):
        return [f"{here} has an unresolved $ref"]
    issues: list[str] = []
    kind = schema.get("type")
    types = kind if isinstance(kind, list) else [kind] if isinstance(kind, str) else []
    if ("object" in types or isinstance(schema.get("properties"), dict)) and schema.get("additionalProperties") is not False:
        issues.append(f"{here} needs additionalProperties: false")
    if "string" in types and not isinstance(schema.get("maxLength"), int) and "enum" not in schema and "const" not in schema:
        issues.append(f"{here} needs maxLength")
    if "array" in types and not isinstance(schema.get("maxItems"), int):
        issues.append(f"{here} needs maxItems")
    for key, value in (schema.get("properties") or {}).items():
        issues.extend(open_paths(value, f"{at}/{key}"))
    if isinstance(schema.get("items"), dict):
        issues.extend(open_paths(schema["items"], f"{at}/items"))
    for key in ("prefixItems", "anyOf", "oneOf", "allOf"):
        for index, value in enumerate(schema.get(key) or []):
            issues.extend(open_paths(value, f"{at}/{key}/{index}"))
    for key, value in (schema.get("$defs") or {}).items():
        issues.extend(open_paths(value, f"{at}/$defs/{key}"))
    return issues


def path_matches(pattern: str, path: str) -> bool:
    expected = [part for part in pattern.split("/") if part]
    actual = [part for part in path.split("?")[0].split("/") if part]
    return len(expected) == len(actual) and all(
        want.startswith(":") or want == got or (got.startswith("${") and got.endswith("}"))
        for want, got in zip(expected, actual)
    )


def check_endpoints(extension_root: Path) -> tuple[list[str], list[str]]:
    try:
        endpoints = resolved_endpoints(extension_root)
    except (ValueError, json.JSONDecodeError) as error:
        return [f"src/extension.json.endpoints: {error}"], []

    failures: list[str] = []
    warnings: list[str] = []
    if not isinstance(endpoints, dict):
        return ["src/extension.json.endpoints must be an object"], []

    for key, endpoint in endpoints.items():
        label = f"src/extension.json.endpoints.{key}"
        if not ENDPOINT_KEY.match(key):
            failures.append(f"{label}: keys are lowercase slugs")
        if not isinstance(endpoint, dict):
            failures.append(f"{label} must be an object")
            continue
        if not public_https(str(endpoint.get("url", ""))):
            failures.append(f"{label}.url must be a public https url without a query, port or credentials")
        paths = endpoint.get("paths")
        if not isinstance(paths, list) or not paths:
            failures.append(f"{label}.paths must be a non-empty list")
            continue
        seen: set[str] = set()
        for index, entry in enumerate(paths):
            at = f"{label}.paths[{index}]"
            if not isinstance(entry, dict):
                failures.append(f"{at} must be an object")
                continue
            method = str(entry.get("method", ""))
            path = str(entry.get("path", ""))
            schema = entry.get("schema") or {}
            if method not in ENDPOINT_METHODS:
                failures.append(f"{at}.method must be one of {sorted(ENDPOINT_METHODS)}")
            if not ENDPOINT_PATH.match(path):
                failures.append(f"{at}.path must start with / and use :name for parameters")
            if f"{method} {path}" in seen:
                failures.append(f"{at}: '{method} {path}' is declared twice")
            seen.add(f"{method} {path}")
            if not isinstance(schema, dict) or set(schema) - set(SCHEMA_PARTS):
                failures.append(f"{at}.schema only takes {', '.join(SCHEMA_PARTS)}")
                continue
            if method in WRITE_METHODS and not schema.get("body"):
                failures.append(f"{at}: {method} paths need a body schema")
            for part in SCHEMA_PARTS:
                for issue in open_paths(schema.get(part) or {}):
                    failures.append(f"{at}.schema.{part}: {issue}")

    for path in source_files(extension_root):
        code = strip_comments(path.read_text(encoding="utf-8"))
        for match in ENDPOINT_CALL.finditer(code):
            key = match.group(1) or match.group(2)
            method = match.group(3).upper()
            quote, target = match.group(4), match.group(5)
            where = f"{path.relative_to(extension_root)}: endpoints.{key}.{match.group(3)}('{target}')"
            endpoint = endpoints.get(key)
            if not isinstance(endpoint, dict):
                failures.append(f"{where} uses an undeclared endpoint")
                continue
            if quote == "`" and "${" in target and target.startswith("${"):
                warnings.append(f"{where} builds its path dynamically and couldn't be checked")
                continue
            declared = [entry for entry in endpoint.get("paths", []) if isinstance(entry, dict) and entry.get("method") == method]
            if not any(path_matches(str(entry.get("path", "")), target) for entry in declared):
                failures.append(f"{where} isn't a declared path")

    return failures, warnings


def check_types(extension_root: Path, template_root: Path, extension_json: dict) -> list[str]:
    if not extension_json.get("endpoints") and not (extension_root / TYPES_FILE).exists():
        return []
    try:
        result = subprocess.run(
            ["bun", str(template_root / "stall.types.ts"), str(extension_root), "--check"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return [f"{TYPES_FILE} couldn't be checked: {error}"]
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        return [detail[-1].removeprefix("[x] ") if detail else f"{TYPES_FILE} is out of date; run bun run types"]
    return []


def strip_comments(code: str) -> str:
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
    return re.sub(r"(?m)(^|[^:'\"`])//.*$", r"\1", code)


def source_files(extension_root: Path) -> list[Path]:
    src = extension_root / "src"
    return [
        path
        for path in src.rglob("*")
        if path.suffix in SOURCE_SUFFIXES and not path.name.endswith(".test.ts")
    ]


def check_banned(label: str, code: str) -> list[str]:
    cleaned = strip_comments(code)
    return [
        f"{label}: uses {name}"
        for name, pattern in BANNED_PATTERNS.items()
        if re.search(pattern, cleaned)
    ]


def check_imports(extension_root: Path, path: Path, code: str) -> list[str]:
    violations: list[str] = []
    label = path.relative_to(extension_root)
    for spec in IMPORT_PATTERN.findall(strip_comments(code)):
        if spec.startswith(".") or spec.startswith("@/"):
            continue
        if spec in HOST_MODULES or spec in BUNDLED_MODULES:
            continue
        violations.append(f"{label}: imports '{spec}', which isn't an allowed host module")
    return violations


def check_source(extension_root: Path) -> list[str]:
    violations: list[str] = []
    for path in source_files(extension_root):
        code = path.read_text(encoding="utf-8")
        violations.extend(check_banned(str(path.relative_to(extension_root)), code))
        violations.extend(check_imports(extension_root, path, code))
    return violations


def check_scopes(extension_json: dict) -> list[str]:
    scopes = extension_json.get("scopes")
    if not isinstance(scopes, list):
        return ["src/extension.json.scopes must be a list (it may be empty)"]
    violations: list[str] = []
    for scope in scopes:
        name, _, mode = str(scope).partition(":")
        if name not in SCOPES or mode not in {"", "write"}:
            violations.append(f"src/extension.json.scopes has unknown scope '{scope}'")
    if len(set(scopes)) != len(scopes):
        violations.append("src/extension.json.scopes has duplicates")
    return violations


def icon_names(template_root: Path) -> set[str]:
    path = template_root / ICONS_DTS
    if not path.exists():
        return set()
    code = path.read_text(encoding="utf-8")
    names: set[str] = set()
    for block in re.findall(r"export\s*\{([^}]*)\}", code):
        for item in block.split(","):
            name = item.strip()
            if name.startswith("St") and not name.startswith("type "):
                names.add(name)
    return names


def union_members(code: str, name: str) -> set[str]:
    match = re.search(rf"export\s+type\s+{name}\s*=([^;]+);", code)
    return set(re.findall(r'"([^"]+)"', match.group(1))) if match else set()


def permission_parts(template_root: Path) -> tuple[set[str], set[str]]:
    path = template_root / USERS_DTS
    if not path.exists():
        return set(), set()
    code = path.read_text(encoding="utf-8")
    return union_members(code, "PermissionModule"), union_members(code, "PermissionAction")


def load_app(extension_root: Path) -> tuple[dict, str]:
    env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    try:
        result = subprocess.run(
            ["bun", str(APP_LOADER), str(extension_root)],
            cwd=extension_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return {}, str(error)
    lines = result.stdout.strip().splitlines()
    if result.returncode != 0 or not lines:
        detail = (result.stderr.strip().splitlines() or ["no output"])[-1]
        return {}, detail
    try:
        return json.loads(lines[-1]), ""
    except json.JSONDecodeError:
        return {}, lines[-1]


def check_permission(
    label: str, value: str, modules: set[str], actions: set[str]
) -> list[str]:
    if value == "":
        return []
    module, _, action = value.partition(":")
    if not modules or not actions:
        return [f"{label}: can't read permission names from {USERS_DTS} in the template"]
    if module not in modules or action not in actions:
        return [f"{label}: '{value}' isn't a valid '<module>:<action>' permission"]
    return []


def check_widgets(
    extension_json: dict, app: dict, template_root: Path
) -> list[str]:
    widgets = extension_json.get("widgets")
    if not isinstance(widgets, list):
        return ["src/extension.json.widgets must be a list (it may be empty)"]

    violations: list[str] = []
    icons = icon_names(template_root)
    modules, actions = permission_parts(template_root)
    handlers = set(app.get("handlers", []))
    paths = {f"/{page}" for page in app.get("pages", [])}
    seen: set[str] = set()

    for index, widget in enumerate(widgets):
        if not isinstance(widget, dict):
            violations.append(f"src/extension.json.widgets[{index}] must be an object")
            continue
        widget_id = str(widget.get("id", ""))
        label = f"widget '{widget_id or index}'"

        if not WIDGET_ID.match(widget_id):
            violations.append(f"{label}: id must match {WIDGET_ID.pattern}")
        if widget_id in seen:
            violations.append(f"{label}: id is used more than once")
        seen.add(widget_id)

        if not str(widget.get("title", "")).strip():
            violations.append(f"{label}: title is required")

        icon = str(widget.get("icon", ""))
        if icon and not icons:
            violations.append(f"{label}: can't read icon names from {ICONS_DTS} in the template")
        elif icon and icon not in icons:
            violations.append(f"{label}: icon '{icon}' isn't a @use-stall/icons export")

        widget_type = widget.get("type")
        if widget_type not in WIDGET_TYPES:
            violations.append(f"{label}: type must be 'action' or 'value'")

        configs = widget.get("configs") or {}
        click = configs.get("on_click") or {}
        click_type = click.get("type")
        click_value = str(click.get("value", ""))
        if click_type not in CLICK_TYPES:
            violations.append(f"{label}: on_click.type must be one of {sorted(CLICK_TYPES)}")

        value_handler = str(configs.get("value_handler", ""))
        badge_handler = str(configs.get("badge_handler", ""))
        if widget_type == "value" and not value_handler:
            violations.append(f"{label}: value widgets need a value_handler")
        if widget_type == "action" and click_type == "none":
            violations.append(f"{label}: action widgets need an on_click other than 'none'")

        violations.extend(
            check_permission(
                label, str(configs.get("required_permission", "")), modules, actions
            )
        )

        names = {"value_handler": value_handler, "badge_handler": badge_handler}
        if click_type == "function":
            names["on_click.value"] = click_value
        for field, name in names.items():
            if field == "on_click.value" and not name:
                violations.append(f"{label}: on_click.value must name a handler")
            elif name and name not in handlers:
                violations.append(f"{label}: {field} '{name}' isn't in app.handlers")

        if click_type == "navigate" and click_value not in paths:
            violations.append(
                f"{label}: on_click.value '{click_value}' must be '/<page id>' of a page in src/app.ts"
            )

    return violations


def check_bundle(dist_file: Path) -> list[str]:
    code = dist_file.read_text(encoding="utf-8")
    code = re.sub(r'window\.__STALL_SHARED_MODULES__(\["[^"]+"\])?', "", code)
    return check_banned("dist/index.js", code)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file_obj:
        for block in iter(lambda: file_obj.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def compute_template_hashes(template_root: Path) -> tuple[dict[str, str], list[str]]:
    failures: list[str] = []
    hashes: dict[str, str] = {}

    for filename in TEMPLATE_LOCKED_FILES:
        template_path = template_root / filename
        if not template_path.exists():
            failures.append(f"template missing file: {template_path}")
            continue
        hashes[filename] = sha256(template_path)

    return hashes, failures


def check_dependency_policy(package_json: dict) -> list[str]:
    violations: list[str] = []
    for section in (
        "dependencies",
        "devDependencies",
        "peerDependencies",
        "optionalDependencies",
    ):
        deps = package_json.get(section, {}) or {}
        if not isinstance(deps, dict):
            violations.append(f"{section} must be an object")
            continue
        for dep_name in deps:
            if dep_name not in ALLOWED_PACKAGE_NAMES:
                violations.append(
                    f"{section} contains disallowed package '{dep_name}'"
                )
    return violations


def check_extension(extension_root: Path, template_root: Path) -> int:
    failures: list[str] = []
    warnings: list[str] = []

    required_files = [
        "stall.config.ts",
        "stall.build.ts",
        "package.json",
        "src/index.ts",
        "src/app.ts",
        "src/look-up.ts",
        "src/extension.json",
    ]
    for required in required_files:
        if not (extension_root / required).exists():
            failures.append(f"missing required file: {required}")

    if failures:
        print("[FAIL] Missing required files:")
        for failure in failures:
            print(f"  - {failure}")
        return 1

    expected_template_hashes, template_failures = compute_template_hashes(
        template_root
    )
    failures.extend(template_failures)

    for filename, expected_hash in expected_template_hashes.items():
        extension_path = extension_root / filename
        if not extension_path.exists():
            warnings.append(f"{filename} is missing; copy it from the template")
            continue
        current_hash = sha256(extension_path)
        if current_hash != expected_hash:
            warnings.append(
                f"{filename} differs from template baseline; deploy will overwrite with template file"
            )

    package_json = read_json(extension_root / "package.json")
    extension_json = read_json(extension_root / "src/extension.json")

    package_version = str(package_json.get("version", "")).strip()
    extension_version = str(extension_json.get("version", "")).strip()
    if not package_version or not extension_version:
        failures.append("missing version in package.json or src/extension.json")
    elif package_version != extension_version:
        failures.append(
            f"version mismatch: package.json={package_version}, src/extension.json={extension_version}"
        )

    failures.extend(check_dependency_policy(package_json))
    failures.extend(check_scopes(extension_json))
    endpoint_failures, endpoint_warnings = check_endpoints(extension_root)
    failures.extend(endpoint_failures)
    warnings.extend(endpoint_warnings)
    if not endpoint_failures:
        failures.extend(check_types(extension_root, template_root, extension_json))
    source_failures = check_source(extension_root)
    failures.extend(source_failures)

    extension_id = str(extension_json.get("id", "")).strip()
    if not extension_id:
        failures.append("src/extension.json.id is required")
    elif extension_id in RESERVED_IDS:
        failures.append(f"src/extension.json.id '{extension_id}' is reserved")

    color = extension_json.get("color")
    if not isinstance(color, str) or not re.fullmatch(r"(#[0-9a-fA-F]{6})?", color):
        failures.append("src/extension.json.color must be a 6-digit hex like #E5484D, or empty")

    if source_failures:
        warnings.append("widgets weren't checked against src/app.ts; fix the source violations first")
    else:
        app, error = load_app(extension_root)
        if error:
            failures.append(f"src/app.ts couldn't be loaded (run bun install): {error}")
        else:
            failures.extend(check_widgets(extension_json, app, template_root))

    entrypoint = extension_json.get("entrypoint", {})
    entrypoint_id = str((entrypoint or {}).get("id", "")).strip()
    entrypoint_type = str((entrypoint or {}).get("type", "")).strip()
    if entrypoint_type not in {"lookup", "page"}:
        failures.append("src/extension.json.entrypoint.type must be 'lookup' or 'page'")
    if not entrypoint_id:
        failures.append("src/extension.json.entrypoint.id is required")

    look_up_content = (extension_root / "src/look-up.ts").read_text(encoding="utf-8")
    app_content = (extension_root / "src/app.ts").read_text(encoding="utf-8")
    index_content = (extension_root / "src/index.ts").read_text(encoding="utf-8")

    if extension_id and f"/extensions/{extension_id}/" not in look_up_content:
        warnings.append(
            "src/look-up.ts does not contain route segment '/extensions/<extension-id>/'"
        )

    if entrypoint_id and (
        f'id: "{entrypoint_id}"' not in look_up_content
        and f"id: '{entrypoint_id}'" not in look_up_content
        and f'id: "{entrypoint_id}"' not in app_content
        and f"id: '{entrypoint_id}'" not in app_content
    ):
        failures.append(
            "entrypoint id is not found in src/look-up.ts or src/app.ts"
        )

    for symbol in ("app", "config", "ui"):
        if not re.search(rf"\b{symbol}\b", index_content):
            warnings.append(f"src/index.ts may not export '{symbol}'")

    dist_file = extension_root / "dist/index.js"
    if not dist_file.exists():
        warnings.append("dist/index.js missing; run bun run build")
    else:
        failures.extend(check_bundle(dist_file))
        size_bytes = dist_file.stat().st_size
        if size_bytes > MAX_HARD_BYTES:
            failures.append(
                f"dist/index.js is {size_bytes} bytes (> {MAX_HARD_BYTES} hard limit)"
            )
        elif size_bytes > MAX_TARGET_BYTES:
            warnings.append(
                f"dist/index.js is {size_bytes} bytes (> {MAX_TARGET_BYTES} target). Add explicit justification."
            )

    if failures:
        print("[FAIL] Compliance checks failed:")
        for failure in failures:
            print(f"  - {failure}")
    else:
        print("[OK] No hard compliance failures")

    if warnings:
        print("[WARN] Follow-up checks:")
        for warning in warnings:
            print(f"  - {warning}")

    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate Stall extension policy and architecture constraints.",
    )
    parser.add_argument(
        "--extension-root",
        default=".",
        help="Path to the extension root directory (default: current directory).",
    )
    parser.add_argument(
        "--template-root",
        required=True,
        help="Path to the template root used to compute expected template hashes.",
    )
    parser.add_argument(
        "--print-endpoints",
        action="store_true",
        help="Print src/extension.json endpoints with $ref schemas resolved, then exit.",
    )
    args = parser.parse_args()

    extension_root = Path(args.extension_root).resolve()
    template_root = Path(args.template_root).resolve()

    if not extension_root.exists():
        print(f"[FAIL] Extension root not found: {extension_root}")
        return 1

    if not template_root.exists():
        print(f"[FAIL] Template root not found: {template_root}")
        return 1

    if args.print_endpoints:
        try:
            print(json.dumps(resolved_endpoints(extension_root)))
        except (ValueError, json.JSONDecodeError) as error:
            print(f"[FAIL] src/extension.json.endpoints: {error}", file=sys.stderr)
            return 1
        return 0

    return check_extension(extension_root, template_root)


if __name__ == "__main__":
    sys.exit(main())
