import argparse
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path


from fast_sync_security import (
    archive_files,
    connect_ssh as secure_connect_ssh,
    check_remote_layout as secure_check_remote_layout,
    get_all_tracked_files as secure_get_all_tracked_files,
    get_changed_files as secure_get_changed_files,
    is_sensitive,
    resolve_app_file,
    verify_remote_files,
)

def load_local_env() -> None:
    """Load simple KEY=VALUE pairs from the workspace .env."""
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)

if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

load_local_env()

LAN_HOST = os.getenv("UNRAID_SSH_HOST", "192.168.8.11")
TAILSCALE_HOST = os.getenv("UNRAID_TAILSCALE_HOST", "100.80.0.4")
PORT = int(os.getenv("UNRAID_SSH_PORT", "22"))
USER = os.getenv("UNRAID_SSH_USER", "root")
PASSWORD = os.getenv("UNRAID_SSH_PASSWORD", "")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "ashan_cn_procurement"
LOCAL_APP_DIR = PROJECT_ROOT / APP_NAME
REMOTE_BENCH = "/home/frappe/frappe-bench"
REMOTE_APPS = f"{REMOTE_BENCH}/apps"
REMOTE_PACKAGE_ROOT = f"{REMOTE_APPS}/{APP_NAME}/{APP_NAME}"

SENSITIVE_APP_SOURCE_PATHS = frozenset({
    f"{APP_NAME}/{APP_NAME}/services/jizhong_history_records.json",
    f"{APP_NAME}/{APP_NAME}/services/qifu_employee_seed.json",
    f"{APP_NAME}/{APP_NAME}/services/qifu_full_40_historical_data.json",
})

def connect_ssh():
    """Connect only when the SSH host key is already trusted."""
    return secure_connect_ssh(LAN_HOST, TAILSCALE_HOST, PORT, USER, PASSWORD)
def get_changed_files():
    """Return safe, non-sensitive changed files within the custom app."""
    return secure_get_changed_files(PROJECT_ROOT, APP_NAME, LOCAL_APP_DIR, SENSITIVE_APP_SOURCE_PATHS)


def get_all_tracked_files():
    """Return tracked app files, excluding bytecode and sensitive data files."""
    return secure_get_all_tracked_files(PROJECT_ROOT, APP_NAME, LOCAL_APP_DIR, SENSITIVE_APP_SOURCE_PATHS)


def _run_remote(client, command, input_bytes=None, timeout=60):
    """Run a remote command and fail when the remote exit status is non-zero."""
    stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
    if input_bytes is not None:
        stdin.write(input_bytes)
        stdin.flush()
    stdin.close()
    output = stdout.read().decode("utf-8", errors="replace")
    error = stderr.read().decode("utf-8", errors="replace")
    status = stdout.channel.recv_exit_status()
    if status != 0:
        raise RuntimeError(f"远端命令失败（退出码 {status}）" + (f"：{error.strip() or output.strip()}" if error.strip() or output.strip() else ""))
    return output, error


def _remote_python(client, code, args=(), timeout=60):
    """Run Python in the Bench container with safely quoted arguments."""
    command = f"docker exec -u frappe -w {REMOTE_BENCH} erpnext16 env/bin/python -c {shlex.quote(code)}"
    suffix = " ".join(shlex.quote(str(value)) for value in args)
    output, _ = _run_remote(client, command + (f" {suffix}" if suffix else ""), timeout=timeout)
    return output.strip()


def check_remote_layout(client, files_to_sync=()):
    """Verify the running app path and a writable source mount before syncing."""
    return secure_check_remote_layout(
        client,
        files_to_sync,
        REMOTE_BENCH,
        REMOTE_APPS,
        REMOTE_PACKAGE_ROOT,
        APP_NAME,
        _run_remote,
        _remote_python,
    )


def inspect_gunicorn_master(client):
    """Find the unique Gunicorn master process by its worker parent relation."""
    code = """import os
processes = {}
for entry in os.listdir('/proc'):
    if entry.isdigit():
        try:
            command = open('/proc/' + entry + '/cmdline', 'rb').read().lower()
            if b'gunicorn' not in command:
                continue
            status = open('/proc/' + entry + '/status', encoding='utf-8').read()
            processes[int(entry)] = int(next(line.split()[1] for line in status.splitlines() if line.startswith('PPid:')))
        except (OSError, StopIteration, ValueError):
            continue
masters = sorted(pid for pid in processes if pid in set(processes.values()))
print(','.join(map(str, masters)))"""
    values = [int(value) for value in _remote_python(client, code, timeout=30).split(",") if value.strip().isdigit()]
    if len(values) != 1:
        raise RuntimeError("无法唯一识别 Gunicorn master；拒绝热重载 Python 代码。")
    return values[0]


def reload_gunicorn_workers(client, expected_master_pid=None):
    """Use SIGHUP on the verified Gunicorn master; never kill processes."""
    expected_master_pid = expected_master_pid or inspect_gunicorn_master(client)
    if inspect_gunicorn_master(client) != expected_master_pid:
        raise RuntimeError("Gunicorn master 在同步期间发生变化；拒绝向新进程发送重载信号。")
    code = "import os,signal,sys; pid=int(sys.argv[1]); cmd=open('/proc/%d/cmdline'%pid,'rb').read().lower(); (b'gunicorn' in cmd) or sys.exit('not Gunicorn'); os.kill(pid,0); os.kill(pid,signal.SIGHUP)"
    _remote_python(client, code, args=(expected_master_pid,), timeout=30)

def fast_sync(targets=None, sync_all=False, check_only=False):
    t0 = time.time()
    
    # 1. 确定需要同步的文件
    files_to_sync = []
    if targets:
        for t in targets:
            tp = Path(t)
            if not tp.is_absolute():
                tp = PROJECT_ROOT / tp
            files_to_sync.append(resolve_app_file(tp, PROJECT_ROOT, LOCAL_APP_DIR, APP_NAME))
    elif sync_all:
        files_to_sync = get_all_tracked_files()
    else:
        files_to_sync = get_changed_files()

    if check_only and sync_all:
        raise ValueError("--check 与 --all 不能同时使用。")
    files_to_sync = [path for path in files_to_sync if not is_sensitive(path, SENSITIVE_APP_SOURCE_PATHS)]
    if not files_to_sync and not check_only:
        print("[FAST-SYNC] 未检测到任何可同步的应用文件，无需同步。")
        return

    # 检查是否有 DocType JSON 变更
    doctype_changed = any(
        "doctype" in f.as_posix().lower() and f.suffix == ".json"
        for f in files_to_sync
    )
    python_changed = any(f.suffix == ".py" for f in files_to_sync)

    print(f"[FAST-SYNC] 待同步文件数: {len(files_to_sync)}")
    for f in files_to_sync[:10]:
        print(f"  -> {f.as_posix()}")
    if len(files_to_sync) > 10:
        print(f"  ... 以及其他 {len(files_to_sync) - 10} 个文件")

    tar_bytes = b"" if check_only else archive_files(
        files_to_sync, PROJECT_ROOT, LOCAL_APP_DIR, APP_NAME, SENSITIVE_APP_SOURCE_PATHS
    )

    client = connect_ssh()
    try:
        layout = check_remote_layout(client, files_to_sync)
        print(f"[FAST-SYNC] 远端包路径已核验；源码挂载持久性：{'是' if layout['persistent_source_mount'] else '未确认'}")
        if check_only:
            print("[FAST-SYNC OK] 只读检查完成，未写入远端。")
            return
        if not layout["persistent_source_mount"]:
            raise RuntimeError("未发现 Bench/apps 或 Bench 持久挂载；拒绝写入易失容器层。")
        master_pid = inspect_gunicorn_master(client) if python_changed else None
        command = f"docker exec -i -u frappe erpnext16 tar -xzf - -C {shlex.quote(REMOTE_APPS)}"
        _, remote_error = _run_remote(client, command, input_bytes=tar_bytes, timeout=120)
        if remote_error.strip():
            print("[FAST-SYNC WARN] 远端解包产生提示信息；后续哈希校验仍会执行。")
        verify_remote_files(client, files_to_sync, PROJECT_ROOT, REMOTE_APPS, _remote_python)
        if python_changed:
            reload_gunicorn_workers(client, master_pid)
    finally:
        client.close()
    elapsed = time.time() - t0
    print(f"[FAST-SYNC OK] 增量流式直推完成！共推送 {len(tar_bytes)} 字节，耗时 {elapsed:.2f} 秒。")
    print("[FAST-SYNC OK] 容器保持热机 (Warm)，会话/Cookie 保持有效，浏览器直接按 F5 刷新即刻生效！")

    if doctype_changed:
        print("\n[WARNING] 检测到 DocType JSON 结构或数据库变更！")
        print("          若涉及新增/修改数据库字段，请在最后执行一次 python scripts/sync_and_migrate.py 以同步数据库表结构。")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ERPNext 16 Ashan 增量流式直推 (Fast Hot-Sync)")
    parser.add_argument("files", nargs="*", help="指定要同步的文件路径（留空则自动检测 git 变更）")
    parser.add_argument("--all", action="store_true", help="全量同步应用内非敏感 tracked 文件")
    parser.add_argument("--check", action="store_true", help="只读检查远端布局与文件目录，不同步")
    args = parser.parse_args()
    try:
        fast_sync(targets=args.files, sync_all=args.all, check_only=args.check)
    except Exception as exc:
        print(f"[FAST-SYNC FAILED] {exc}", file=sys.stderr)
        raise SystemExit(1)
