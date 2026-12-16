"""Native mode: RSFC, OpenSSF Scorecard and Gitleaks as installed programs
(RESQUI_<TOOL>_BIN) instead of Docker containers. The tools are faked."""

import io
import json
import os
import stat
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from resqui.core import Context
from resqui.executors import ExecutorInitError, NativeExecutor, NativeToolError, native_binary
from resqui.plugins.gitleaks import Gitleaks
from resqui.plugins.openssfscorecard import OpenSSFScorecard
from resqui.plugins.rsfc import RSFC


def make_script(directory, name, body):
    """Create an executable shell script and return its path."""
    path = os.path.join(directory, name)
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


def fake_native_executor(run):
    """A NativeExecutor whose run() is `run` (no binary needed)."""
    executor = NativeExecutor.__new__(NativeExecutor)
    executor.path = "/opt/tools/bin/tool"
    executor.run = run
    return executor


class TestNativeExecutor(unittest.TestCase):
    def test_native_binary_reads_the_variable(self):
        with patch.dict(os.environ, {"RESQUI_X_BIN": " x "}, clear=True):
            self.assertEqual(native_binary("RESQUI_X_BIN"), "x")
        with patch.dict(os.environ, {"RESQUI_X_BIN": ""}, clear=True):
            self.assertIsNone(native_binary("RESQUI_X_BIN"))
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(native_binary("RESQUI_X_BIN"))

    def test_missing_command_names_the_variable(self):
        with self.assertRaises(ExecutorInitError) as cm:
            NativeExecutor("/nonexistent/tool", "RESQUI_X_BIN")
        self.assertIn("RESQUI_X_BIN=/nonexistent/tool: command not found", str(cm.exception))

    def test_a_binary_that_cannot_start_raises_native_tool_error(self):
        with tempfile.TemporaryDirectory() as d:
            tool = os.path.join(d, "tool")
            with open(tool, "wb") as f:
                f.write(b"\x00not an executable format")
            os.chmod(tool, 0o755)
            executor = NativeExecutor(tool, "RESQUI_X_BIN")
            with self.assertRaises(NativeToolError):
                executor.run(["version"])

    def test_run_passes_arguments_cwd_and_env(self):
        with tempfile.TemporaryDirectory() as d:
            tool = make_script(d, "tool", 'echo "$PWD $FOO $1 $2"')
            executor = NativeExecutor(tool, "RESQUI_X_BIN")
            p = executor.run(["a", "b"], cwd=d, env={"FOO": "foo", "PATH": os.environ["PATH"]})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.strip(), f"{os.path.realpath(d)} foo a b")


class TestRecordToolVersion(unittest.TestCase):
    def _plugin(self):
        plugin = Gitleaks.__new__(Gitleaks)
        return plugin

    def test_version_like_output_is_recorded(self):
        plugin = self._plugin()
        with redirect_stdout(io.StringIO()):
            plugin.record_tool_version("8.30.1\n")
        self.assertEqual(plugin.version, "8.30.1")

    def test_other_output_is_recorded_as_unknown(self):
        for reported in ("version is set by build process", "devel"):
            plugin = self._plugin()
            out = io.StringIO()
            with redirect_stdout(out):
                plugin.record_tool_version(reported)
            self.assertEqual(plugin.version, "unknown")
            self.assertIn("could not read its version", out.getvalue())

    def test_same_version_with_or_without_v_keeps_the_pin(self):
        plugin = self._plugin()
        out = io.StringIO()
        with redirect_stdout(out):
            plugin.record_tool_version("v8.24.2")
        self.assertEqual(plugin.version, Gitleaks.version)
        self.assertEqual(out.getvalue(), "")

    def test_empty_output_keeps_the_pin(self):
        plugin = self._plugin()
        plugin.record_tool_version("")
        self.assertEqual(plugin.version, Gitleaks.version)


class TestRSFCNative(unittest.TestCase):
    def setUp(self):
        self.somef_cache = tempfile.TemporaryDirectory()
        self.addCleanup(self.somef_cache.cleanup)
        self.calls = []
        self.envs = []

    def _plugin(self, local_path=None, report_version="0.2.4"):
        def run(command, cwd=None, env=None):
            self.calls.append((command, cwd))
            self.envs.append(env)
            output_dir = os.path.join(cwd, "rsfc_output")
            os.makedirs(output_dir, exist_ok=True)
            check = {
                "test_id": "https://w3id.org/rsfc/test/RSFC-15-1",
                "output": "true",
                "process": "p",
                "evidence": "e",
                "status": {"@id": "schema:CompletedActionStatus"},
                "checkingSoftware": {"name": "RSFC", "softwareVersion": report_version},
            }
            with open(os.path.join(output_dir, "rsfc_assessment.json"), "w") as f:
                json.dump({"checks": [check]}, f)
            with open(os.path.join(output_dir, "somef_assessment.json"), "w") as f:
                json.dump({}, f)
            return SimpleNamespace(stdout="", stderr="", returncode=0)

        plugin = RSFC.__new__(RSFC)
        plugin.context = Context(github_token="token", local_path=local_path)
        object.__setattr__(plugin.context, "somef_cache_dir", self.somef_cache.name)
        plugin.executor = fake_native_executor(run)
        plugin._cache = {}
        return plugin

    def test_init_uses_native_executor_when_variable_is_set(self):
        with tempfile.TemporaryDirectory() as d:
            tool = make_script(d, "rsfc", "exit 0")
            with patch.dict(os.environ, {"RESQUI_RSFC_BIN": tool}, clear=True):
                plugin = RSFC(Context(github_token="token"))
        self.assertIsInstance(plugin.executor, NativeExecutor)
        self.assertTrue(plugin.native)

    def test_init_uses_docker_without_the_variable(self):
        with patch.dict(os.environ, {}, clear=True), patch(
            "resqui.plugins.rsfc.DockerExecutor"
        ) as docker:
            plugin = RSFC(Context(github_token="token"))
        docker.assert_called_once_with(RSFC.image_url)
        self.assertFalse(plugin.native)

    def test_init_fails_when_the_command_is_missing(self):
        with patch.dict(os.environ, {"RESQUI_RSFC_BIN": "/nonexistent/rsfc"}, clear=True):
            with self.assertRaises(ExecutorInitError):
                RSFC(Context(github_token="token"))

    def test_runs_in_the_workspace_without_docker_arguments(self):
        plugin = self._plugin()
        with redirect_stdout(io.StringIO()), patch.dict(os.environ, {}, clear=True):
            result = plugin.software_has_license("https://github.com/example/repo", "abc")

        self.assertTrue(result.success)
        command, cwd = self.calls[0]
        self.assertEqual(command[:4], ["--repo", "https://github.com/example/repo", "-b", "abc"])
        self.assertEqual(command[command.index("-t") + 1], "token")
        self.assertIn("-s", command)
        self.assertNotIn("--entrypoint", command)
        self.assertNotIn("-P", command)
        self.assertTrue(os.path.basename(cwd).startswith("resqui-rsfc-"))

    def test_somef_is_found_next_to_the_real_rsfc(self):
        """RSFC runs `somef` by name: its environment's bin comes first on PATH,
        found through symlinks (uv links <prefix>/bin/rsfc to the environment)."""
        with tempfile.TemporaryDirectory() as d:
            env_bin = os.path.join(d, "uv-tools", "rsfc", "bin")
            os.makedirs(env_bin)
            make_script(env_bin, "rsfc", "exit 0")
            os.makedirs(os.path.join(d, "bin"))
            os.symlink(os.path.join(env_bin, "rsfc"), os.path.join(d, "bin", "rsfc"))
            plugin = self._plugin()
            plugin.executor.path = os.path.join(d, "bin", "rsfc")
            with redirect_stdout(io.StringIO()), patch.dict(os.environ, {"PATH": "/usr/bin"}, clear=True):
                plugin.execute("https://github.com/example/repo", "abc")
            self.assertEqual(
                self.envs[0]["PATH"], os.pathsep.join([os.path.realpath(env_bin), "/usr/bin"])
            )

    def test_shared_workspace_does_not_change_native_runs(self):
        plugin = self._plugin()
        with tempfile.TemporaryDirectory() as root, redirect_stdout(io.StringIO()), patch.dict(
            os.environ,
            {"RESQUI_SHARED_WORKDIR": root, "RESQUI_DOCKER_WORK_VOLUME": "vol"},
            clear=True,
        ):
            plugin.execute("https://github.com/example/repo", "abc")
        command, _ = self.calls[0]
        self.assertEqual(command[0], "--repo")

    def test_records_the_version_that_ran_and_warns_once(self):
        plugin = self._plugin(report_version="0.2.4")
        out = io.StringIO()
        with redirect_stdout(out), patch.dict(os.environ, {}, clear=True):
            plugin.execute("https://github.com/example/repo", "abc")
            plugin.execute("https://github.com/example/repo", "def")

        self.assertEqual(plugin.version, "0.2.4")
        self.assertEqual(RSFC.version, "0.2.3")
        self.assertEqual(out.getvalue().count("differs from the pinned version"), 1)

    def test_matching_version_prints_no_warning(self):
        plugin = self._plugin(report_version=RSFC.version)
        out = io.StringIO()
        with redirect_stdout(out), patch.dict(os.environ, {}, clear=True):
            plugin.execute("https://github.com/example/repo", "abc")
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(plugin.version, RSFC.version)

    def test_caches_somef_output_and_reuses_it_by_local_path(self):
        plugin = self._plugin()
        with redirect_stdout(io.StringIO()), patch.dict(os.environ, {}, clear=True):
            plugin.execute("https://github.com/example/repo", "abc")
            plugin._cache = {}
            plugin.execute("https://github.com/example/repo", "abc")

        command, cwd = self.calls[1]
        metadata = command[command.index("--metadata") + 1]
        self.assertEqual(metadata, os.path.join(cwd, "somef_output.json"))
        self.assertNotIn("-s", command)

    def test_local_path_mode_passes_the_project_path(self):
        with tempfile.TemporaryDirectory() as project:
            plugin = self._plugin(local_path=project)
            with redirect_stdout(io.StringIO()), patch.dict(os.environ, {}, clear=True):
                plugin.execute(project, "local")
            command, _ = self.calls[0]
        self.assertEqual(command[:2], ["--local", os.path.abspath(project)])
        for remote_option in ("--repo", "-b", "-t"):
            self.assertNotIn(remote_option, command)


class TestScorecardNative(unittest.TestCase):
    def _plugin(self, stdout, returncode=0):
        self.calls = []

        def run(command, cwd=None, env=None, check=False):
            self.calls.append((command, env))
            if check and returncode:
                raise subprocess.CalledProcessError(returncode, ["scorecard"], stdout, "boom")
            return SimpleNamespace(stdout=stdout, stderr="boom", returncode=returncode)

        plugin = OpenSSFScorecard.__new__(OpenSSFScorecard)
        plugin.context = Context(github_token="token")
        plugin.executor = fake_native_executor(run)
        plugin._cache = {}
        return plugin

    def test_init_skips_the_docker_pull_and_reads_the_version(self):
        with tempfile.TemporaryDirectory() as d:
            tool = make_script(d, "scorecard", 'echo "GitVersion:    v5.7.0"; echo "GoVersion: go1"')
            out = io.StringIO()
            with patch.dict(os.environ, {"RESQUI_SCORECARD_BIN": tool}, clear=True), patch.object(
                OpenSSFScorecard, "instantiate"
            ) as pull, redirect_stdout(out):
                plugin = OpenSSFScorecard(Context(github_token="token"))
        pull.assert_not_called()
        self.assertIsInstance(plugin.executor, NativeExecutor)
        self.assertEqual(plugin.version, "v5.7.0")
        self.assertIn("differs from the pinned version v5.6.0", out.getvalue())

    def test_init_pulls_the_image_without_the_variable(self):
        with patch.dict(os.environ, {}, clear=True), patch(
            "resqui.plugins.openssfscorecard.subprocess.run"
        ) as run:
            plugin = OpenSSFScorecard(Context(github_token="token"))
        self.assertEqual(run.call_args[0][0][:2], ["docker", "pull"])
        self.assertIsNone(plugin.executor)

    def test_runs_the_binary_with_the_token_in_its_environment(self):
        payload = {"scorecard": {"version": "v5.7.0"}, "checks": [{"name": "CI-Tests", "score": 3}]}
        plugin = self._plugin(json.dumps(payload))
        out = io.StringIO()
        with redirect_stdout(out):
            result = plugin.execute("https://github.com/example/repo.git", "abc")

        self.assertEqual(result, payload)
        command, env = self.calls[0]
        self.assertNotIn("docker", command)
        self.assertNotIn("token", " ".join(command))
        self.assertEqual(command[command.index("--repo") + 1], "https://github.com/example/repo")
        self.assertEqual(command[-2:], ["--format", "json"])
        self.assertEqual(env["GITHUB_TOKEN"], "token")
        self.assertEqual(plugin.version, "v5.7.0")
        self.assertIn("differs from the pinned version v5.6.0", out.getvalue())

    def test_host_credentials_scorecard_prefers_are_removed(self):
        payload = {"scorecard": {"version": "v5.6.0"}, "checks": []}
        plugin = self._plugin(json.dumps(payload))
        host = {"GITHUB_AUTH_TOKEN": "other", "GH_TOKEN": "x", "GITHUB_APP_ID": "1", "KEEP": "k"}
        with patch.dict(os.environ, host, clear=True):
            plugin.execute("https://github.com/example/repo", "abc")
        _, env = self.calls[0]
        self.assertEqual(env, {"KEEP": "k", "GITHUB_TOKEN": "token"})

    def test_docker_command_line_has_no_token(self):
        plugin = OpenSSFScorecard.__new__(OpenSSFScorecard)
        plugin.context = Context(github_token="secret-token")
        plugin._cache = {}
        failure = subprocess.CalledProcessError(1, ["docker"], "", "rate limited")
        with patch("resqui.plugins.openssfscorecard.subprocess.run", side_effect=failure) as run, \
                redirect_stdout(io.StringIO()), self.assertRaises(subprocess.CalledProcessError):
            plugin.execute("https://github.com/example/repo", "abc")
        command = run.call_args[0][0]
        self.assertNotIn("secret-token", " ".join(command))
        self.assertEqual(command[command.index("-e") + 1], "GITHUB_TOKEN")
        self.assertEqual(run.call_args[1]["env"]["GITHUB_TOKEN"], "secret-token")

    def test_failure_raises_called_process_error(self):
        plugin = self._plugin("", returncode=1)
        with redirect_stdout(io.StringIO()), self.assertRaises(subprocess.CalledProcessError):
            plugin.execute("https://github.com/example/repo", "abc")


class TestGitleaksNative(unittest.TestCase):
    def test_init_records_the_installed_version(self):
        with tempfile.TemporaryDirectory() as d:
            tool = make_script(d, "gitleaks", 'echo "8.30.1"')
            out = io.StringIO()
            with redirect_stdout(out), patch.dict(
                os.environ, {"RESQUI_GITLEAKS_BIN": tool}, clear=True
            ):
                plugin = Gitleaks(Context(github_token=None))
        self.assertTrue(plugin.native)
        self.assertEqual(plugin.version, "8.30.1")
        self.assertIn("differs from the pinned version 8.24.2", out.getvalue())

    def test_init_uses_docker_without_the_variable(self):
        with patch.dict(os.environ, {}, clear=True), patch(
            "resqui.plugins.gitleaks.DockerExecutor"
        ) as docker:
            plugin = Gitleaks(Context(github_token=None))
        docker.assert_called_once_with(Gitleaks.image_url)
        self.assertFalse(plugin.native)

    def _scan(self, report, stderr):
        calls = []

        def run(command, cwd=None, env=None):
            calls.append(command)
            with open(command[command.index("-r") + 1], "w") as f:
                json.dump(report, f)
            return SimpleNamespace(stdout="", stderr=stderr, returncode=0 if not report else 1)

        def fake_clone(args, **kwargs):
            os.makedirs(args[3], exist_ok=True)

        plugin = Gitleaks.__new__(Gitleaks)
        plugin.context = Context(github_token=None)
        plugin.executor = fake_native_executor(run)
        with patch.dict(os.environ, {}, clear=True), patch(
            "resqui.plugins.gitleaks.subprocess.run", side_effect=fake_clone
        ):
            result = plugin.no_leaked_credentials("https://github.com/example/repo", "abc")
        return result, calls[0]

    def test_host_gitleaks_configuration_is_removed(self):
        envs = []

        def run(command, cwd=None, env=None):
            envs.append(env)
            with open(command[command.index("-r") + 1], "w") as f:
                json.dump([], f)
            return SimpleNamespace(stdout="", stderr="no leaks found", returncode=0)

        plugin = Gitleaks.__new__(Gitleaks)
        plugin.context = Context(github_token=None)
        plugin.executor = fake_native_executor(run)
        host = {"GITLEAKS_CONFIG": "/etc/allow.toml", "GITLEAKS_CONFIG_TOML": "x",
                "GIT_DIR": "/elsewhere/.git", "KEEP": "k"}
        with patch.dict(os.environ, host, clear=True), patch(
            "resqui.plugins.gitleaks.subprocess.run",
            side_effect=lambda args, **kw: os.makedirs(args[3], exist_ok=True),
        ):
            plugin.no_leaked_credentials("https://github.com/example/repo", "abc")
        self.assertEqual(
            envs[0], {"KEEP": "k", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        )

    def test_scans_the_clone_in_place(self):
        result, command = self._scan([], "INF no leaks found")
        self.assertTrue(result.success)
        self.assertEqual(command[0], "git")
        clone = command[1]
        self.assertTrue(os.path.basename(clone).startswith("resqui-gitleaks-"))
        self.assertEqual(command[2:], ["-r", os.path.join(clone, "report.json")])

    def test_findings_fail_the_check(self):
        result, _ = self._scan([{"RuleID": "generic-api-key"}], "WRN leaks found: 1")
        self.assertFalse(result.success)


if __name__ == "__main__":
    unittest.main()
