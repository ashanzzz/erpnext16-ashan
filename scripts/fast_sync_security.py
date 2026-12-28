"""Security helpers for the Ashan ERPNext hot-sync command.

This module deliberately contains no application business logic.  It validates
local paths and SSH/remote file operations used by ``fast_sync.py``.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import shlex
import tarfile
from pathlib import Path
from typing import Iterable, Sequence

import paramiko


def known_hosts_path() -> Path:
    """Return the OpenSSH known_hosts file used for strict host verification."""
    return Path.home() / ".ssh" / "known_hosts"


def connect_ssh(
    lan_host: str,
    tailscale_host: str,
    port: int,
    user: str,
    password: str,
):
    """Connect only to a host whose key is already present in known_hosts."""
    known_hosts = known_hosts_path()
    if not known_hosts.is_file():
        raise ConnectionError(f"拒绝 SSH 连接：未找到已配置的主机密钥文件 {known_hosts}")

    errors = []
    for host in dict.fromkeys((lan_host, tailscale_host)):
        client = paramiko.SSHClient()
        try:
            client.load_system_host_keys(str(known_hosts))
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
            client.connect(
                host,
                port=port,
                username=user,
                password=password or None,
                timeout=8,
                allow_agent=True,
                look_for_keys=True,
            )
            return client
        except Exception as exc:  # noqa: BLE001 - preserve safe connection boundary
            client.close()
            errors.append(f"{host} ({type(exc).__name__})")
    raise ConnectionError("SSH 连接失败或主机密钥未验证：" + ", ".join(errors))


def is_sensitive(rel_path: Path, sensitive_paths: Iterable[str]) -> bool:
    """Return whether a relative app path is explicitly excluded from sync."""
    return rel_path.as_posix() in set(sensitive_paths)


def resolve_app_file(raw_path, project_root: Path, local_app_dir: Path, app_name: str) -> Path:
    """Resolve a regular file and prove it is inside the custom app directory."""
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = project_root / candidate
    if candidate.is_symlink():
        raise ValueError(f"拒绝同步符号链接：{raw_path}")
    try:
        resolved = candidate.resolve(strict=True)
        rel_to_app = resolved.relative_to(local_app_dir.resolve(strict=True))
        rel_to_repo = resolved.relative_to(project_root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise ValueError(f"同步目标必须是仓库内 {app_name} 下的现存文件：{raw_path}") from exc
    if not resolved.is_file() or not rel_to_app.parts:
        raise ValueError(f"同步目标不是应用目录中的普通文件：{raw_path}")
    return Path(rel_to_repo.as_posix())


def get_changed_files(
    project_root: Path,
    app_name: str,
    local_app_dir: Path,
    sensitive_paths: Iterable[str],
):
    """Return modified, staged, or untracked existing files under the custom app."""
    proc = subprocess.run(
        ["git", "-C", str(project_root), "status", "--porcelain=v1", "-z", "--", app_name],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError("无法读取 Git 工作区状态；拒绝自动同步。")

    sensitive = set(sensitive_paths)
    records = proc.stdout.decode("utf-8", errors="replace").split("\0")
    files = []
    index = 0
    while index < len(records):
        record = records[index]
        index += 1
        if len(record) < 4:
            continue
        status = record[:2]
        rel_path = record[3:]
        if "R" in status or "C" in status:
            index += 1
        candidate = project_root / rel_path
        if not candidate.is_file() or rel_path.endswith(".pyc") or "__pycache__" in rel_path:
            continue
        try:
            safe_rel = resolve_app_file(candidate, project_root, local_app_dir, app_name)
        except ValueError:
            continue
        if safe_rel.as_posix() not in sensitive:
            files.append(safe_rel)
    return list(dict.fromkeys(files))


def get_all_tracked_files(
    project_root: Path,
    app_name: str,
    local_app_dir: Path,
    sensitive_paths: Iterable[str],
):
    """Return tracked app files, excluding bytecode and sensitive data files."""
    proc = subprocess.run(
        ["git", "-C", str(project_root), "ls-files", "-z", "--", app_name],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError("无法列出 Git 跟踪文件；拒绝全量同步。")
    sensitive = set(sensitive_paths)
    files = []
    for raw_path in proc.stdout.decode("utf-8", errors="replace").split("\0"):
        if not raw_path:
            continue
        candidate = project_root / raw_path
        if not candidate.is_file() or raw_path.endswith(".pyc") or "__pycache__" in raw_path:
            continue
        try:
            safe_rel = resolve_app_file(candidate, project_root, local_app_dir, app_name)
        except ValueError:
            continue
        if safe_rel.as_posix() not in sensitive:
            files.append(safe_rel)
    return list(dict.fromkeys(files))


def check_remote_layout(
    client,
    files_to_sync,
    remote_bench: str,
    remote_apps: str,
    remote_package_root: str,
    app_name: str,
    run_remote,
    remote_python,
):
    """Verify container identity, app path, and persistent bind mounts for every target."""
    inspect, _ = run_remote(
        client,
        "docker inspect -f '{{.State.Running}}|{{json .Mounts}}' erpnext16",
        timeout=30,
    )
    parts = inspect.strip().split("|", 1)
    if len(parts) != 2 or parts[0].lower() != "true":
        raise RuntimeError("目标 erpnext16 容器不存在或未运行；拒绝同步。")
    try:
        mounts = json.loads(parts[1])
    except json.JSONDecodeError as exc:
        raise RuntimeError("无法安全解析容器挂载；拒绝同步。") from exc
    import_path = remote_python(
        client,
        "import pathlib, ashan_cn_procurement; print(pathlib.Path(ashan_cn_procurement.__file__).resolve())",
    )
    if import_path != f"{remote_package_root}/__init__.py":
        raise RuntimeError("远端应用包路径与仓库布局不一致；拒绝同步。")
    for rel_path in files_to_sync:
        parent = f"{remote_apps}/{rel_path.as_posix()}".rsplit("/", 1)[0]
        run_remote(client, f"docker exec erpnext16 test -d {shlex.quote(parent)}", timeout=30)

    app_source_root = f"{remote_apps}/{app_name}"
    persistent_mounts = [
        mount.get("Destination", "").rstrip("/")
        for mount in mounts
        if isinstance(mount, dict)
        and mount.get("Type") == "bind"
        and mount.get("RW") is True
        and (
            mount.get("Destination") in {remote_bench, remote_apps, app_source_root}
            or mount.get("Destination", "").startswith(f"{app_source_root}/")
        )
    ]

    def is_covered(remote_path):
        return any(
            remote_path == destination or remote_path.startswith(f"{destination}/")
            for destination in persistent_mounts
        )

    persistent = bool(files_to_sync) and all(
        is_covered(f"{remote_apps}/{rel_path.as_posix()}")
        for rel_path in files_to_sync
    )
    return {"persistent_source_mount": persistent}


def archive_files(
    files_to_sync: Sequence[Path],
    project_root: Path,
    local_app_dir: Path,
    app_name: str,
    sensitive_paths: Iterable[str],
) -> bytes:
    """Build an in-memory archive containing only validated, non-sensitive files."""
    sensitive = set(sensitive_paths)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for rel_path in files_to_sync:
            rel = rel_path.as_posix()
            if rel in sensitive:
                continue
            local_path = project_root / rel_path
            if resolve_app_file(local_path, project_root, local_app_dir, app_name) != rel_path:
                raise ValueError(f"同步目标路径发生变化：{rel}")
            archive.add(local_path, arcname=rel, recursive=False)
    buf.seek(0)
    return buf.getvalue()


def verify_remote_files(
    client,
    files_to_sync: Sequence[Path],
    project_root: Path,
    remote_apps: str,
    remote_python,
):
    """Compare remote and local SHA-256 after extraction."""
    for rel_path in files_to_sync:
        local_path = project_root / rel_path
        local_hash = hashlib.sha256(local_path.read_bytes()).hexdigest()
        remote_path = f"{remote_apps}/{rel_path.as_posix()}"
        code = (
            "import hashlib,sys; "
            "print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())"
        )
        remote_hash = remote_python(client, code, args=(remote_path,), timeout=30)
        if remote_hash != local_hash:
            raise RuntimeError(f"远端文件哈希核验失败：{rel_path.as_posix()}")
