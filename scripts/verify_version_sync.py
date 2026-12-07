#!/usr/bin/env python3
"""Verify ashan_cn_procurement version consistency across local, GitHub, and Unraid."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
INIT_PATH = REPO_ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "__init__.py"
PYPROJECT_PATH = REPO_ROOT / "ashan_cn_procurement" / "pyproject.toml"
CHANGELOG_PATH = REPO_ROOT / "CHANGELOG.md"
GITHUB_REPO = "ashanzzz/erpnext16-ashan"


def extract_version(text: str) -> str | None:
    """Extract __version__ string from an __init__.py payload."""
    match = re.search(r"""^\s*__version__\s*=\s*["']([^"']+)["']""", text, re.M)
    return match.group(1).strip() if match else None


def load_local_env() -> dict[str, str]:
    """Load simple KEY=VALUE entries from .env if present."""
    env: dict[str, str] = {}
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        return env
    for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key:
            env[key] = value.strip().strip('"').strip("'")
    return env


def run_cmd(args: list[str], timeout: int = 12) -> tuple[int, str, str]:
    """Execute a subprocess command and capture decoded output."""
    proc = subprocess.run(
        args,
        cwd=REPO_ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def verify_local() -> tuple[list[str], str | None]:
    """Validate local __init__.py, pyproject.toml, and CHANGELOG.md alignment."""
    errors: list[str] = []
    if not INIT_PATH.exists():
        return [f"Missing {INIT_PATH}"], None

    version = extract_version(INIT_PATH.read_text(encoding="utf-8"))
    if not version:
        errors.append(f"__version__ not found in {INIT_PATH}")
        return errors, None

    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        errors.append(f"Version {version!r} must follow SemVer X.Y.Z.")
    elif int(version.split(".")[0]) < 2:
        errors.append(f"Version {version!r} must be >= 2.0.0 to align with v2.x releases.")

    pyproject_text = PYPROJECT_PATH.read_text(encoding="utf-8") if PYPROJECT_PATH.exists() else ""
    has_dynamic = bool(re.search(r"""^\s*dynamic\s*=\s*\[[^\]]*["']version["']""", pyproject_text, re.M))
    static_match = re.search(r"""^\s*version\s*=\s*["']([^"']+)["']""", pyproject_text, re.M)
    if not has_dynamic:
        if not static_match or static_match.group(1).strip() != version:
            errors.append(
                "ashan_cn_procurement/pyproject.toml must use dynamic = [\"version\"] "
                f"or match __version__ ({version})."
            )

    changelog_text = CHANGELOG_PATH.read_text(encoding="utf-8") if CHANGELOG_PATH.exists() else ""
    heading_pattern = re.compile(rf"^##\s+\[v?{re.escape(version)}\]", re.M)
    if not heading_pattern.search(changelog_text):
        errors.append(f"CHANGELOG.md is missing an entry heading for [{version}].")

    return errors, version


def query_github() -> dict[str, str]:
    """Fetch main HEAD sha, __version__, and latest tags via gh CLI."""
    rc, commit_out, err = run_cmd(["gh", "api", f"repos/{GITHUB_REPO}/commits/main"])
    if rc != 0:
        return {"error": err or "gh api commits/main failed"}
    commit_data = json.loads(commit_out)

    rc2, init_out, err2 = run_cmd(
        ["gh", "api", f"repos/{GITHUB_REPO}/contents/ashan_cn_procurement/ashan_cn_procurement/__init__.py"]
    )
    gh_version = "?"
    if rc2 == 0:
        content = base64.b64decode(json.loads(init_out)["content"]).decode("utf-8", "replace")
        gh_version = extract_version(content) or "?"

    rc3, tags_out, _ = run_cmd(["gh", "api", f"repos/{GITHUB_REPO}/tags?per_page=3"])
    latest_tag = "?"
    if rc3 == 0:
        tags = json.loads(tags_out)
        if tags:
            latest_tag = tags[0].get("name", "?")

    return {
        "version": gh_version,
        "sha": commit_data.get("sha", "?")[:12],
        "full_sha": commit_data.get("sha", ""),
        "latest_tag": latest_tag,
    }


def query_unraid(env: dict[str, str]) -> dict[str, str]:
    """Inspect live erpnext16 container version and revision over SSH."""
    user = env.get("UNRAID_SSH_USER", "root")
    host = env.get("UNRAID_TAILSCALE_HOST") or env.get("UNRAID_SSH_HOST") or "100.80.0.4"
    port = env.get("UNRAID_SSH_PORT", "22")
    container = env.get("CONTAINER_NAME", "erpnext16")
    remote_cmd = (
        f"docker inspect {container} --format "
        "'{{.Config.Image}}|{{index .Config.Labels \"org.opencontainers.image.version\"}}|"
        "{{index .Config.Labels \"com.ashan.erpnext.custom-app.revision\"}}'; "
        f"docker exec {container} cat /home/frappe/frappe-bench/apps/"
        "ashan_cn_procurement/ashan_cn_procurement/__init__.py"
    )
    rc, out, err = run_cmd(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-p", str(port), f"{user}@{host}", remote_cmd],
        timeout=15,
    )
    if rc != 0:
        return {"error": err or f"SSH to {user}@{host}:{port} failed"}

    lines = out.splitlines()
    meta = lines[0].split("|") if lines else []
    init_body = "\n".join(lines[1:])
    live_version = extract_version(init_body) or "?"
    return {
        "image": meta[0] if len(meta) > 0 else "?",
        "image_version": meta[1] if len(meta) > 1 else "?",
        "revision": (meta[2][:12] if len(meta) > 2 and meta[2] else "?"),
        "full_revision": meta[2] if len(meta) > 2 else "",
        "version": live_version,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify ashan_cn_procurement version alignment.")
    parser.add_argument("--check-remote", action="store_true", help="Also compare GitHub main and Unraid live container.")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if remote versions or revisions differ.")
    args = parser.parse_args()

    errors, local_ver = verify_local()
    _, branch, _ = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    _, head_sha, _ = run_cmd(["git", "rev-parse", "HEAD"])
    _, head_tags, _ = run_cmd(["git", "tag", "--points-at", "HEAD"])

    print(f"[LOCAL]  version={local_ver or '?'}  branch={branch}  sha={head_sha[:12]}  tags={head_tags or '-'}")
    if errors:
        for err in errors:
            print(f"ERROR: {err}")
        return 1

    if not args.check_remote:
        print("PASS: local version metadata is consistent")
        return 0

    gh_info = query_github()
    if "error" in gh_info:
        print(f"[GITHUB] ERROR: {gh_info['error']}")
        return 1 if args.strict else 0
    print(f"[GITHUB] version={gh_info['version']}  sha={gh_info['sha']}  latest_tag={gh_info['latest_tag']}")

    unraid_info = query_unraid(load_local_env())
    if "error" in unraid_info:
        print(f"[UNRAID] ERROR: {unraid_info['error']}")
        return 1 if args.strict else 0
    print(
        f"[UNRAID] version={unraid_info['version']}  revision={unraid_info['revision']}  "
        f"image={unraid_info['image']} ({unraid_info['image_version']})"
    )

    mismatches: list[str] = []
    if local_ver != gh_info["version"]:
        mismatches.append(f"local ({local_ver}) != GitHub ({gh_info['version']})")
    if local_ver != unraid_info["version"]:
        mismatches.append(f"local ({local_ver}) != Unraid ({unraid_info['version']})")
    if gh_info["full_sha"] and unraid_info["full_revision"] and gh_info["full_sha"] != unraid_info["full_revision"]:
        mismatches.append(f"GitHub sha ({gh_info['sha']}) != Unraid container revision ({unraid_info['revision']})")

    if mismatches:
        print("DRIFT DETECTED:")
        for item in mismatches:
            print(f"  - {item}")
        return 1 if args.strict else 0

    print("PASS: local, GitHub main, and Unraid container versions are aligned")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
