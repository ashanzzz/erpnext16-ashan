import ast
import io
import json
import os
import shlex
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fast_sync
import fast_sync_security


class FakeChannel:
    def __init__(self, exit_status=0):
        self.exit_status = exit_status

    def recv_exit_status(self):
        return self.exit_status


class FakeStream:
    def __init__(self, value=b"", exit_status=0):
        self.value = value
        self.channel = FakeChannel(exit_status)

    def read(self):
        return self.value


class FakeStdin:
    def write(self, _value):
        pass

    def flush(self):
        pass

    def close(self):
        pass


class FakeClient:
    def __init__(self, output=b"ok\n", error=b"", exit_status=0):
        self.output = output
        self.error = error
        self.exit_status = exit_status
        self.command = None
        self.closed = False

    def exec_command(self, command, timeout=None):
        self.command = command
        return FakeStdin(), FakeStream(self.output, self.exit_status), FakeStream(self.error)

    def close(self):
        self.closed = True


class FastSyncRemoteCommandTests(unittest.TestCase):
    APP_FILE = Path("ashan_cn_procurement/ashan_cn_procurement/hooks.py")
    APP_PACKAGE_FILE = Path("ashan_cn_procurement/ashan_cn_procurement/services/authorization_service.py")

    def test_sites_only_mount_does_not_mark_app_source_persistent(self):
        inspect_output = "true|" + json.dumps([
            {"Type": "bind", "Source": "/mnt/cache/appdata/erpnext16/sites", "Destination": "/home/frappe/frappe-bench/sites", "RW": True}
        ])
        with (
            mock.patch.object(fast_sync, "_run_remote", return_value=(inspect_output, "")),
            mock.patch.object(fast_sync, "_remote_python", return_value=f"{fast_sync.REMOTE_PACKAGE_ROOT}/__init__.py"),
        ):
            layout = fast_sync.check_remote_layout(FakeClient(), [self.APP_FILE])

        self.assertFalse(layout["persistent_source_mount"])

    def test_writable_app_source_mount_is_persistent(self):
        inspect_output = "true|" + json.dumps([
            {"Type": "bind", "Source": "/mnt/cache/appdata/erpnext16/apps", "Destination": fast_sync.REMOTE_APPS, "RW": True}
        ])
        with (
            mock.patch.object(fast_sync, "_run_remote", return_value=(inspect_output, "")),
            mock.patch.object(fast_sync, "_remote_python", return_value=f"{fast_sync.REMOTE_PACKAGE_ROOT}/__init__.py"),
        ):
            layout = fast_sync.check_remote_layout(FakeClient(), [self.APP_FILE])

        self.assertTrue(layout["persistent_source_mount"])

    def test_read_only_app_source_mount_is_not_hot_syncable(self):
        inspect_output = "true|" + json.dumps([
            {"Type": "bind", "Source": "/mnt/cache/appdata/erpnext16/apps", "Destination": fast_sync.REMOTE_APPS, "RW": False}
        ])
        with (
            mock.patch.object(fast_sync, "_run_remote", return_value=(inspect_output, "")),
            mock.patch.object(fast_sync, "_remote_python", return_value=f"{fast_sync.REMOTE_PACKAGE_ROOT}/__init__.py"),
        ):
            layout = fast_sync.check_remote_layout(FakeClient(), [self.APP_FILE])

        self.assertFalse(layout["persistent_source_mount"])

    def test_tmpfs_mount_is_not_proof_of_persistent_source(self):
        inspect_output = "true|" + json.dumps([
            {"Type": "tmpfs", "Source": "", "Destination": fast_sync.REMOTE_APPS, "RW": True}
        ])
        with (
            mock.patch.object(fast_sync, "_run_remote", return_value=(inspect_output, "")),
            mock.patch.object(fast_sync, "_remote_python", return_value=f"{fast_sync.REMOTE_PACKAGE_ROOT}/__init__.py"),
        ):
            layout = fast_sync.check_remote_layout(FakeClient(), [self.APP_FILE])

        self.assertFalse(layout["persistent_source_mount"])

    def test_partial_package_mount_does_not_cover_all_selected_files(self):
        inspect_output = "true|" + json.dumps([
            {"Type": "bind", "Source": "/srv/erpnext/app-package", "Destination": fast_sync.REMOTE_PACKAGE_ROOT, "RW": True}
        ])
        files = [self.APP_PACKAGE_FILE, Path("ashan_cn_procurement/pyproject.toml")]
        with (
            mock.patch.object(fast_sync, "_run_remote", return_value=(inspect_output, "")),
            mock.patch.object(fast_sync, "_remote_python", return_value=f"{fast_sync.REMOTE_PACKAGE_ROOT}/__init__.py"),
        ):
            layout = fast_sync.check_remote_layout(FakeClient(), files)

        self.assertFalse(layout["persistent_source_mount"])

    def test_remote_command_fails_on_nonzero_exit_status(self):
        client = FakeClient(output=b"partial output", error=b"remote failure", exit_status=23)

        with self.assertRaisesRegex(RuntimeError, "退出码 23"):
            fast_sync._run_remote(client, "false")

    def test_write_sync_refuses_unconfirmed_persistence_before_remote_extract(self):
        client = FakeClient()
        target = "ashan_cn_procurement/ashan_cn_procurement/ashan_cn_procurement/page/payroll_settlement_workbench/payroll_settlement_workbench.js"
        with (
            mock.patch.object(fast_sync, "connect_ssh", return_value=client),
            mock.patch.object(fast_sync, "check_remote_layout", return_value={"persistent_source_mount": False}),
            mock.patch.object(fast_sync, "_run_remote") as remote_command,
        ):
            with self.assertRaisesRegex(RuntimeError, "拒绝写入易失容器层"):
                fast_sync.fast_sync(targets=[target])

        self.assertFalse(any("tar -xzf" in call.args[1] for call in remote_command.call_args_list))
        self.assertTrue(client.closed)

    def test_remote_python_quotes_positional_arguments(self):
        client = FakeClient(b"  digest  \n")

        result = fast_sync._remote_python(
            client,
            "import sys; print(sys.argv[0])",
            args=("/home/frappe/path with spaces/file.json",),
        )

        self.assertEqual(result, "digest")
        argv = shlex.split(client.command)
        python_index = next(index for index, value in enumerate(argv) if value.endswith("/python"))
        self.assertEqual(argv[python_index + 1], "-c")
        self.assertEqual(argv[python_index + 2], "import sys; print(sys.argv[0])")
        self.assertEqual(argv[python_index + 3], "/home/frappe/path with spaces/file.json")

    def test_gunicorn_discovery_code_is_valid_python_and_returns_unique_pid(self):
        client = FakeClient()
        with mock.patch.object(fast_sync, "_remote_python", return_value="913") as remote:
            pid = fast_sync.inspect_gunicorn_master(client)

        self.assertEqual(pid, 913)
        ast.parse(remote.call_args.args[1])

    def test_gunicorn_discovery_rejects_ambiguous_processes(self):
        with mock.patch.object(fast_sync, "_remote_python", return_value="913,914"):
            with self.assertRaisesRegex(RuntimeError, "无法唯一识别"):
                fast_sync.inspect_gunicorn_master(FakeClient())

    def test_reload_passes_the_verified_pid_as_a_real_argument(self):
        with (
            mock.patch.object(fast_sync, "inspect_gunicorn_master", return_value=913),
            mock.patch.object(fast_sync, "_remote_python") as remote,
        ):
            fast_sync.reload_gunicorn_workers(FakeClient(), 913)

        call = remote.call_args
        self.assertEqual(call.kwargs["args"], (913,))
        self.assertIn("sys.argv[1]", call.args[1])
        ast.parse(call.args[1])

    def test_reload_refuses_pid_change(self):
        with mock.patch.object(fast_sync, "inspect_gunicorn_master", return_value=914):
            with self.assertRaisesRegex(RuntimeError, "发生变化"):
                fast_sync.reload_gunicorn_workers(FakeClient(), 913)


if __name__ == "__main__":
    unittest.main()

class FakeSSHClient:
    def __init__(self, fail_connect=False):
        self.fail_connect = fail_connect
        self.policy = None
        self.host_keys_path = None
        self.closed = False

    def load_system_host_keys(self, path):
        self.host_keys_path = path

    def set_missing_host_key_policy(self, policy):
        self.policy = policy

    def connect(self, host, **_kwargs):
        if self.fail_connect:
            raise fast_sync_security.paramiko.SSHException("untrusted host")
        self.host = host

    def close(self):
        self.closed = True


class FastSyncSSHTrustTests(unittest.TestCase):
    def test_ssh_uses_reject_policy_and_existing_known_hosts(self):
        with tempfile.TemporaryDirectory(prefix="fast-sync-known-hosts-") as directory:
            known_hosts = Path(directory) / "known_hosts"
            known_hosts.write_text("trusted host key fixture", encoding="utf-8")
            client = FakeSSHClient()
            with (
                mock.patch.object(fast_sync_security, "known_hosts_path", return_value=known_hosts),
                mock.patch.object(fast_sync_security.paramiko, "SSHClient", return_value=client),
            ):
                connected = fast_sync_security.connect_ssh("lan.example", "tail.example", 22, "root", "secret")

        self.assertIs(connected, client)
        self.assertEqual(client.host_keys_path, str(known_hosts))
        self.assertIsInstance(client.policy, fast_sync_security.paramiko.RejectPolicy)
        self.assertEqual(client.host, "lan.example")

    def test_ssh_refuses_to_connect_without_known_hosts_file(self):
        with (
            mock.patch.object(fast_sync_security, "known_hosts_path", return_value=Path("Z:/missing/known_hosts")),
            mock.patch.object(fast_sync_security.paramiko, "SSHClient") as ssh_client,
        ):
            with self.assertRaisesRegex(ConnectionError, "未找到已配置的主机密钥"):
                fast_sync_security.connect_ssh("lan.example", "tail.example", 22, "root", "secret")

        ssh_client.assert_not_called()

class FastSyncArchiveSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory(prefix="fast-sync-security-")
        self.root = Path(self.tempdir.name)
        self.app = self.root / "ashan_cn_procurement"
        self.app.mkdir()
        self.source = self.app / "app.py"
        self.source.write_text("safe source", encoding="utf-8")
        self.secret = self.app / "private.json"
        self.secret.write_text("private seed", encoding="utf-8")
        self.relative_source = Path("ashan_cn_procurement/app.py")
        self.relative_secret = Path("ashan_cn_procurement/private.json")

    def tearDown(self):
        self.tempdir.cleanup()

    def test_resolve_app_file_rejects_paths_outside_custom_app(self):
        outside = self.root / "outside.py"
        outside.write_text("not app code", encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "仓库内"):
            fast_sync_security.resolve_app_file(outside, self.root, self.app, "ashan_cn_procurement")

    def test_resolve_app_file_rejects_symlinks(self):
        link = self.app / "linked.py"
        try:
            os.symlink(self.source, link)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Symlink creation is unavailable: {type(exc).__name__}")

        with self.assertRaisesRegex(ValueError, "符号链接"):
            fast_sync_security.resolve_app_file(link, self.root, self.app, "ashan_cn_procurement")

    def test_archive_contains_only_explicit_safe_non_sensitive_files(self):
        payload = fast_sync_security.archive_files(
            [self.relative_source, self.relative_secret],
            self.root,
            self.app,
            "ashan_cn_procurement",
            {self.relative_secret.as_posix()},
        )

        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
            names = archive.getnames()
            self.assertEqual(names, [self.relative_source.as_posix()])
            self.assertEqual(archive.extractfile(names[0]).read(), b"safe source")

