import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

BACKEND_ROOT = str(Path(__file__).resolve().parents[3])

_CHILD_SCRIPT = """
import json, os, sys
if os.name != "nt":
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))

from driftgate.domain.dsl import evaluate_mapping

req = json.loads(sys.stdin.read())
mapping = req["mapping"]
payloads = req["payloads"]
optional = set(req.get("optional_fields", []))
out = []
for p in payloads:
    r = evaluate_mapping(mapping, p, optional_fields=optional)
    out.append({
        "ok": r.ok,
        "value": r.value,
        "error": r.error,
        "field": r.field,
        "matched_paths": r.matched_paths,
    })
sys.stdout.write(json.dumps(out))
"""


def run_mapping_in_sandbox(
    *,
    mapping: dict[str, Any],
    payloads: list[dict[str, Any]],
    optional_fields: set[str] | None = None,
    timeout_s: float = 2.0,
) -> tuple[bool, list[dict[str, Any]], int, str | None]:
    """Run candidate mapping in an isolated child process (empty env, rlimits, timeout)."""
    req_json = json.dumps(
        {
            "mapping": mapping,
            "payloads": payloads,
            "optional_fields": sorted(optional_fields or set()),
        }
    )
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _CHILD_SCRIPT],
            input=req_json,
            capture_output=True,
            text=True,
            env={"PYTHONPATH": BACKEND_ROOT},
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired:
        wall_ms = int((time.monotonic() - t0) * 1000)
        return False, [], wall_ms, f"Sandbox execution exceeded {timeout_s}s timeout"

    wall_ms = int((time.monotonic() - t0) * 1000)
    if proc.returncode != 0:
        return False, [], wall_ms, f"Sandbox exited {proc.returncode}: {proc.stderr[:300]}"

    try:
        results = json.loads(proc.stdout)
        return True, results, wall_ms, None
    except json.JSONDecodeError as exc:
        return False, [], wall_ms, f"Invalid sandbox output: {exc}"


_RENDERED_CHILD_SCRIPT = """
import json, os, sys
if os.name != "nt":
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))

req = json.loads(sys.stdin.read())
ns = {}
exec(req["code"], ns)
fn = ns[req["fn_name"]]
out = []
for p in req["payloads"]:
    try:
        out.append({"ok": True, "value": fn(p)})
    except Exception as exc:
        out.append({"ok": False, "error": str(exc)})
sys.stdout.write(json.dumps(out))
"""


def run_rendered_code_in_sandbox(
    *,
    code: str,
    fn_name: str,
    payloads: list[dict[str, Any]],
    timeout_s: float = 2.0,
) -> tuple[bool, list[dict[str, Any]], str | None]:
    """Run deterministically rendered adapter code in isolated child process for V11."""
    req_json = json.dumps({"code": code, "fn_name": fn_name, "payloads": payloads})
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _RENDERED_CHILD_SCRIPT],
            input=req_json,
            capture_output=True,
            text=True,
            env={},
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, [], "Rendered sandbox timeout"
    if proc.returncode != 0:
        return False, [], proc.stderr[:300]
    try:
        return True, json.loads(proc.stdout), None
    except json.JSONDecodeError as exc:
        return False, [], str(exc)
