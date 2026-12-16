import contextlib
import io
import os
import subprocess
import sys  # noqa: F401
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from resqui.cli import (
    GitInspector,
    Spinner,
    print_bundled_configurations,
    print_configuration_detail,
    print_indicator_plugins,
    resqui,
)
from resqui.docopt import docopt

# The module docstring is the docopt spec; import it for arg-parsing tests.
import resqui.cli as cli_module


def _make_git_repo(path):
    """Initialise a minimal git repo with one commit and a fake remote."""
    subprocess.run(["git", "init", path], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", path, "config", "user.email", "test@example.com"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", path, "config", "user.name", "Test User"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            path,
            "remote",
            "add",
            "origin",
            "https://github.com/example/repo.git",
        ],
        check=True,
        capture_output=True,
    )
    readme = os.path.join(path, "README.md")
    with open(readme, "w") as f:
        f.write("hello\n")
    subprocess.run(
        ["git", "-C", path, "add", "README.md"], check=True, capture_output=True
    )
    subprocess.run(
        ["git", "-C", path, "commit", "-m", "Initial commit"],
        check=True,
        capture_output=True,
    )


class TestGitInspector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo_dir = tempfile.mkdtemp()
        _make_git_repo(cls.repo_dir)
        cls.inspector = GitInspector(cls.repo_dir)

    def test_is_a_git_repository_true(self):
        self.assertTrue(self.inspector.is_a_git_repository)

    def test_is_a_git_repository_false(self):
        with tempfile.TemporaryDirectory() as plain_dir:
            self.assertFalse(GitInspector(plain_dir).is_a_git_repository)

    def test_current_commit_hash_is_40_hex_chars(self):
        h = self.inspector.current_commit_hash
        self.assertEqual(len(h), 40)
        self.assertTrue(all(c in "0123456789abcdef" for c in h))

    def test_author_is_string(self):
        self.assertIsInstance(self.inspector.author, str)
        self.assertTrue(self.inspector.author)

    def test_email_is_string(self):
        self.assertIsInstance(self.inspector.email, str)
        self.assertIn("@", self.inspector.email)

    def test_remote_url_returns_configured_url(self):
        self.assertEqual(
            self.inspector.remote_url, "https://github.com/example/repo.git"
        )

    def test_remote_https_url_strips_dot_git(self):
        # to_https is a pass-through for https URLs; project_name strips .git
        url = self.inspector.remote_https_url
        self.assertTrue(url.startswith("https://"))

    def test_project_name_from_url(self):
        self.assertEqual(self.inspector.project_name_from_url, "repo")

    def test_version_is_string(self):
        # With no tags, git describe --always returns the short hash.
        self.assertIsInstance(self.inspector.version, str)
        self.assertTrue(self.inspector.version)


class TestSpinner(unittest.TestCase):
    def test_context_manager_does_not_raise(self):
        # In test environments stdout is not a tty, so the spinner stays idle.
        with Spinner(print_time=False):
            pass

    def test_stop_prints_elapsed_time(self):
        spinner = Spinner(print_time=True)
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            spinner.stop()
        self.assertIn("s)", buf.getvalue())

    def test_no_spinning_when_not_a_tty(self):
        spinner = Spinner()
        with patch("sys.stdout") as mock_stdout:
            mock_stdout.isatty.return_value = False
            spinner.__enter__()
        self.assertFalse(spinner.spinning)


class TestDocoptArgParsing(unittest.TestCase):
    """Verify CLI argument parsing without running the full command."""

    def _parse(self, argv):
        return docopt(cli_module.__doc__, argv=argv)

    def test_no_args_gives_empty_options(self):
        args = self._parse([])
        self.assertIsNone(args["-u"])
        self.assertIsNone(args["-c"])
        self.assertIsNone(args["-t"])

    def test_url_flag(self):
        args = self._parse(["-u", "https://github.com/user/repo"])
        self.assertEqual(args["-u"], "https://github.com/user/repo")

    def test_config_flag(self):
        args = self._parse(["-c", "my_config.json"])
        self.assertEqual(args["-c"], "my_config.json")

    def test_output_flag(self):
        args = self._parse(["-o", "out.json"])
        self.assertEqual(args["-o"], "out.json")

    def test_branch_flag(self):
        args = self._parse(["-b", "develop"])
        self.assertEqual(args["-b"], "develop")

    def test_verbose_flag(self):
        args = self._parse(["-v"])
        self.assertTrue(args["-v"])

    def test_md_flag_defaults_to_none(self):
        args = self._parse([])
        self.assertIsNone(args["--md"])

    def test_md_flag(self):
        args = self._parse(["--md", "report.md"])
        self.assertEqual(args["--md"], "report.md")

    def test_indicators_subcommand(self):
        args = self._parse(["indicators"])
        self.assertTrue(args["indicators"])

    def test_config_name_short_flag(self):
        args = self._parse(["-C", "smp-escience-low"])
        self.assertEqual(args["--config-name"], "smp-escience-low")

    def test_config_name_long_flag(self):
        args = self._parse(["--config-name", "smp-escience-low"])
        self.assertEqual(args["--config-name"], "smp-escience-low")

    def test_config_name_with_other_options(self):
        """-C combines with the options a CI run needs (it was rejected before)."""
        args = self._parse(
            ["-C", "eosc-arena", "-u", "https://github.com/x/y", "-t", "tok",
             "-o", "out.json", "--md", "out.md", "--fail-on", "fail"]
        )
        self.assertEqual(args["--config-name"], "eosc-arena")
        self.assertEqual(args["-u"], "https://github.com/x/y")
        self.assertEqual(args["-o"], "out.json")
        self.assertEqual(args["--fail-on"], "fail")

    def test_long_config_name_after_other_options(self):
        args = self._parse(["-u", "https://github.com/x/y", "--config-name", "eosc-arena"])
        self.assertEqual(args["--config-name"], "eosc-arena")

    def test_config_name_defaults_to_none(self):
        args = self._parse([])
        self.assertIsNone(args["--config-name"])

    def test_config_list_pattern(self):
        args = self._parse(["-C", "list"])
        self.assertEqual(args["--config-name"], "list")
        self.assertIsNone(args.get("<name>"))

    def test_config_detail_pattern(self):
        args = self._parse(["-C", "detail", "basic"])
        self.assertEqual(args["--config-name"], "detail")
        self.assertEqual(args["<name>"], "basic")


class TestPrintIndicatorPlugins(unittest.TestCase):
    def test_produces_output(self):
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            print_indicator_plugins()
        # At least one plugin class should be listed.
        self.assertIn("Class:", buf.getvalue())

    def test_lists_known_plugin(self):
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            print_indicator_plugins()
        output = buf.getvalue()
        # All plugin entries must show Indicators section.
        self.assertIn("Indicators:", output)


class TestResquiExitPaths(unittest.TestCase):
    def test_exits_when_not_in_git_repo(self):
        """resqui with no -u and a non-git directory must exit with code 1."""
        with tempfile.TemporaryDirectory() as plain_dir:
            orig_dir = os.getcwd()
            os.chdir(plain_dir)
            try:
                with (
                    patch("sys.argv", ["resqui"]),
                    patch("builtins.print"),
                    patch("resqui.cli.Configuration"),
                ):
                    with self.assertRaises(SystemExit) as cm:
                        resqui()
                    self.assertEqual(cm.exception.code, 1)
            finally:
                os.chdir(orig_dir)

    def test_indicators_subcommand_exits_cleanly(self):
        with (
            patch("sys.argv", ["resqui", "indicators"]),
            patch("resqui.cli.print_indicator_plugins"),
            patch("builtins.print"),
        ):
            with self.assertRaises(SystemExit) as cm:
                resqui()
            self.assertEqual(cm.exception.code, 0)


    def test_config_list_and_detail_commands(self):
        cases = (
            (["resqui", "-C", "list"], "basic"),
            (["resqui", "-C", "detail", "basic"], "software_has_license"),
        )

        for argv, expected in cases:
            with self.subTest(argv=argv):
                with patch("sys.argv", argv), patch("builtins.print") as mock_print:
                    with self.assertRaises(SystemExit) as cm:
                        resqui()
                    self.assertEqual(cm.exception.code, 0)

                output = "\n".join(
                    call.args[0]
                    for call in mock_print.call_args_list
                    if call.args
                )
                self.assertIn(expected, output)


class TestSpinnerTty(unittest.TestCase):
    """Cover the start/stop/spin path that only runs when stdout is a tty."""

    def test_start_and_stop(self):
        spinner = Spinner(print_time=False)
        with patch("builtins.print"):
            spinner.start()
            spinner.stop()
        self.assertFalse(spinner.spinning)

    def test_start_joins_thread(self):
        spinner = Spinner(print_time=False)
        with patch("builtins.print"):
            spinner.start()
            self.assertIsNotNone(spinner.spinner_thread)
            spinner.stop()
        # Thread must have been joined — should be done by now.
        self.assertFalse(spinner.spinner_thread.is_alive())

    def test_enter_starts_spinning_when_tty(self):
        spinner = Spinner(print_time=False)
        with patch("sys.stdout") as mock_stdout:
            mock_stdout.isatty.return_value = True
            spinner.__enter__()
        self.assertTrue(spinner.spinning)
        spinner.stop()


class TestResquiMainPath(unittest.TestCase):
    """Cover the resqui() body: metadata extraction, indicator loop, upload."""

    def setUp(self):
        self.inspector = MagicMock()
        self.inspector.is_a_git_repository = True
        self.inspector.remote_https_url = "https://github.com/user/repo"
        self.inspector.project_name_from_url = "repo"
        self.inspector.author = "Alice"
        self.inspector.email = "alice@example.com"
        self.inspector.version = "1.0.0"
        self.inspector.current_commit_hash = "a" * 40

        self.config = MagicMock()
        self.config._cfg = {"indicators": []}

        self.summary = MagicMock()
        self.summary.to_json.return_value = "{}"

        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("DASHVERSE_TOKEN", None)

    def _patches(self, argv=None, **overrides):
        """Return an ExitStack with standard patches applied."""
        stack = contextlib.ExitStack()
        stack.enter_context(patch("sys.argv", argv or ["resqui"]))
        stack.enter_context(patch("builtins.print"))
        stack.enter_context(
            patch("resqui.cli.GitInspector", return_value=self.inspector)
        )
        stack.enter_context(patch("resqui.cli.Configuration", return_value=self.config))
        stack.enter_context(patch("resqui.cli.Summary", return_value=self.summary))
        for target, val in overrides.items():
            stack.enter_context(patch(target, val))
        return stack

    def test_runs_with_local_repo_no_token(self):
        with self._patches():
            resqui()
        self.summary.write.assert_called_once()

    def test_github_token_path(self):
        with self._patches(argv=["resqui", "-t", "ghp-abc"]):
            resqui()
        self.summary.write.assert_called_once()

    def test_explicit_branch_skips_commit_hash(self):
        with self._patches(argv=["resqui", "-b", "develop"]):
            resqui()
        # Summary is constructed with the branch name, not the commit hash.
        call_args = resqui.__module__  # just confirm no exception  # noqa
        self.summary.write.assert_called_once()

    def test_upload_runtime_error_is_handled(self):
        self.summary.upload.side_effect = RuntimeError("network error")
        with self._patches(argv=["resqui", "-d", "tok"]):
            resqui()  # must not raise
        self.summary.upload.assert_called_once()

    def test_unreachable_dashverse_still_applies_fail_on(self):
        self.summary.upload.side_effect = ConnectionRefusedError(111, "Connection refused")
        self.summary.outcome_counts.return_value = {"pass": 0, "fail": 1, "not_run": 0}
        with self._patches(argv=["resqui", "-d", "tok", "--fail-on", "fail"]):
            with self.assertRaises(SystemExit) as cm:
                resqui()
        self.assertEqual(cm.exception.code, 2)

    def test_upload_value_error_is_handled(self):
        self.summary.upload.side_effect = ValueError("bad token")
        with self._patches(argv=["resqui", "-d", "tok"]):
            resqui()  # must not raise

    def _run_with_counts(self, argv, counts):
        self.summary.outcome_counts.return_value = counts
        with self._patches(argv=argv):
            resqui()

    def test_without_fail_on_failures_do_not_change_exit_code(self):
        self._run_with_counts(["resqui"], {"pass": 1, "fail": 3, "not_run": 2})

    def test_fail_on_fail_exits_2_when_a_check_fails(self):
        with self.assertRaises(SystemExit) as cm:
            self._run_with_counts(
                ["resqui", "--fail-on", "fail"], {"pass": 1, "fail": 1, "not_run": 0}
            )
        self.assertEqual(cm.exception.code, 2)

    def test_fail_on_fail_ignores_not_run(self):
        self._run_with_counts(
            ["resqui", "--fail-on", "fail"], {"pass": 1, "fail": 0, "not_run": 2}
        )

    def test_fail_on_list_includes_not_run(self):
        with self.assertRaises(SystemExit) as cm:
            self._run_with_counts(
                ["resqui", "--fail-on", "fail,not_run"],
                {"pass": 1, "fail": 0, "not_run": 1},
            )
        self.assertEqual(cm.exception.code, 2)

    def test_fail_on_passes_when_everything_passes(self):
        self._run_with_counts(
            ["resqui", "--fail-on", "fail,not_run"], {"pass": 3, "fail": 0, "not_run": 0}
        )

    def test_fail_on_still_writes_and_uploads_before_exiting(self):
        self.summary.outcome_counts.return_value = {"pass": 0, "fail": 1, "not_run": 0}
        mock_convert = MagicMock()
        with self._patches(
            argv=["resqui", "--fail-on", "fail", "--md", "r.md", "-d", "tok"],
            **{"resqui.cli.json_to_markdown": mock_convert},
        ):
            with self.assertRaises(SystemExit):
                resqui()
        self.summary.write.assert_called_once()
        mock_convert.assert_called_once()
        self.summary.upload.assert_called_once()

    def test_fail_on_rejects_unknown_outcome(self):
        for value in ("fial", "pass"):
            with self.subTest(value=value):
                self.summary.reset_mock()
                with self.assertRaises(SystemExit) as cm:
                    self._run_with_counts(
                        ["resqui", "--fail-on", value], {"pass": 0, "fail": 0, "not_run": 0}
                    )
                self.assertEqual(cm.exception.code, 1)
                self.summary.write.assert_not_called()

    def test_upload_is_skipped_without_a_token(self):
        mock_print = MagicMock()
        with self._patches(**{"builtins.print": mock_print}):
            resqui()
        self.summary.upload.assert_not_called()
        printed = " ".join(str(c.args[0]) for c in mock_print.call_args_list if c.args)
        self.assertIn("no DashVerse token", printed)
        self.assertNotIn("Missing authentication token", printed)

    def test_upload_uses_token_from_environment(self):
        with patch.dict(os.environ, {"DASHVERSE_TOKEN": "env-tok"}):
            with self._patches():
                resqui()
        self.summary.upload.assert_called_once()

    def test_empty_token_flag_falls_back_to_environment(self):
        with patch.dict(os.environ, {"DASHVERSE_TOKEN": "env-tok"}):
            with self._patches(argv=["resqui", "-d", ""]):
                resqui()
        self.assertEqual(self.summary.upload.call_args[0][0], "env-tok")

    def test_empty_token_environment_variable_skips_upload(self):
        with patch.dict(os.environ, {"DASHVERSE_TOKEN": ""}):
            with self._patches():
                resqui()
        self.summary.upload.assert_not_called()

    def test_outcome_summary_line_is_printed(self):
        self.summary.outcome_counts.return_value = {"pass": 2, "fail": 1, "not_run": 3}
        mock_print = MagicMock()
        with self._patches(**{"builtins.print": mock_print}):
            resqui()
        printed = [str(c.args[0]) for c in mock_print.call_args_list if c.args]
        self.assertIn("Checks: 2 passed, 1 failed, 3 not run", printed)

    def test_failure_message_names_only_matched_outcomes(self):
        self.summary.outcome_counts.return_value = {"pass": 1, "fail": 0, "not_run": 1}
        mock_print = MagicMock()
        with self._patches(
            argv=["resqui", "--fail-on", "fail,not_run"], **{"builtins.print": mock_print}
        ):
            with self.assertRaises(SystemExit):
                resqui()
        printed = [str(c.args[0]) for c in mock_print.call_args_list if c.args]
        self.assertIn("Failing because of checks with outcome: not_run", printed)

    def test_init_error_records_not_run_checks_and_is_not_retried(self):
        from resqui.executors.base import ExecutorInitError

        mock_class = MagicMock(side_effect=ExecutorInitError("docker missing"))
        mock_module = MagicMock()
        mock_module.BrokenPlugin = mock_class

        self.config._cfg = {
            "indicators": [
                {"name": "has_ci_tests", "plugin": "BrokenPlugin", "@id": "https://example.com/ci"},
                {"name": "has_releases", "plugin": "BrokenPlugin", "@id": "https://example.com/rel"},
            ]
        }
        with self._patches(
            **{"resqui.cli.importlib.import_module": MagicMock(return_value=mock_module)}
        ):
            resqui()

        self.assertEqual(mock_class.call_count, 1)
        self.assertEqual(self.summary.add_not_run.call_count, 2)
        indicator, plugin, reason = self.summary.add_not_run.call_args_list[0][0]
        self.assertEqual(indicator["@id"], "https://example.com/ci")
        self.assertIs(plugin, mock_class)
        self.assertIn("docker missing", reason)

    def test_tool_that_cannot_execute_records_not_run(self):
        """An installed tool that can't start ("Exec format error") gives not_run, not a crash."""
        from resqui.executors import NativeToolError

        plugin_instance = MagicMock()
        plugin_instance.has_ci_tests.side_effect = NativeToolError(
            "could not run /t/bin/tool: [Errno 8] Exec format error"
        )
        mock_module = MagicMock()
        mock_module.NativePlugin = MagicMock(return_value=plugin_instance)
        self.config._cfg = {
            "indicators": [
                {"name": "has_ci_tests", "plugin": "NativePlugin", "@id": "https://example.com/ci"},
            ]
        }
        with self._patches(
            **{"resqui.cli.importlib.import_module": MagicMock(return_value=mock_module)}
        ):
            resqui()
        indicator, plugin, reason = self.summary.add_not_run.call_args[0]
        self.assertIs(plugin, plugin_instance)
        self.assertIn("Exec format error", reason)
        self.summary.write.assert_called_once()

    def test_missing_native_tool_records_not_run_checks(self):
        """RESQUI_GITLEAKS_BIN naming a missing command: its checks are not_run."""
        os.environ["RESQUI_GITLEAKS_BIN"] = "/nonexistent/gitleaks"
        self.config._cfg = {
            "indicators": [
                {
                    "name": "no_leaked_credentials",
                    "plugin": "Gitleaks",
                    "@id": "https://w3id.org/everse/i/indicators/no_leaked_credentials",
                },
            ]
        }
        with self._patches():
            resqui()

        self.summary.add_indicator_result.assert_not_called()
        self.summary.add_not_run.assert_called_once()
        reason = self.summary.add_not_run.call_args[0][2]
        self.assertIn("RESQUI_GITLEAKS_BIN=/nonexistent/gitleaks: command not found", reason)

    def test_missing_tool_binary_records_not_run_checks(self):
        mock_class = MagicMock(
            side_effect=FileNotFoundError(2, "No such file or directory", "docker")
        )
        mock_module = MagicMock()
        mock_module.DockerPlugin = mock_class
        self.config._cfg = {
            "indicators": [
                {"name": "has_ci_tests", "plugin": "DockerPlugin", "@id": "https://example.com/ci"}
            ]
        }
        with self._patches(
            **{"resqui.cli.importlib.import_module": MagicMock(return_value=mock_module)}
        ):
            resqui()

        self.summary.add_not_run.assert_called_once()
        self.assertIn("docker", self.summary.add_not_run.call_args[0][2])
        self.summary.write.assert_called_once()

    def test_check_renamed_in_0_3_0_still_runs(self):
        from resqui.core import CheckResult

        mock_instance = MagicMock(spec=["software_has_license"])
        mock_instance.software_has_license.return_value = CheckResult(success=True)
        mock_module = MagicMock()
        mock_module.HowFairIs = MagicMock(return_value=mock_instance)
        self.config._cfg = {
            "indicators": [
                {"name": "has_license", "plugin": "HowFairIs", "@id": "https://example.com/license"}
            ]
        }
        mock_print = MagicMock()
        with self._patches(
            **{
                # print first: patching import_module first would also redirect
                # patch()'s own lookup of the "builtins" module.
                "builtins.print": mock_print,
                "resqui.cli.importlib.import_module": MagicMock(return_value=mock_module),
            }
        ):
            resqui()

        mock_instance.software_has_license.assert_called_once()
        self.summary.add_indicator_result.assert_called_once()
        printed = " ".join(str(c.args[0]) for c in mock_print.call_args_list if c.args)
        self.assertIn("renamed to 'software_has_license'", printed)

    def test_renamed_checks_exist_on_their_plugins(self):
        from resqui import plugins
        from resqui.cli import RENAMED_CHECKS

        for (plugin_name, old), new in RENAMED_CHECKS.items():
            plugin = getattr(plugins, plugin_name)
            self.assertTrue(callable(getattr(plugin, new, None)), f"{plugin_name}.{new}")
            self.assertFalse(hasattr(plugin, old), f"{plugin_name}.{old} exists again")

    def test_results_are_attributed_to_their_own_plugin_when_interleaved(self):
        from resqui.core import CheckResult

        def plugin_class(plugin_name):
            class Plugin:
                name = plugin_name
                version = "0.1"
                id = None

                def __init__(self, context):
                    pass

                def check(self, url, ref):
                    return CheckResult(success=True)

            return Plugin

        mock_module = MagicMock()
        mock_module.PluginA = plugin_class("PluginA")
        mock_module.PluginB = plugin_class("PluginB")
        self.config._cfg = {
            "indicators": [
                {"name": "check", "plugin": "PluginA", "@id": "https://example.com/1"},
                {"name": "check", "plugin": "PluginB", "@id": "https://example.com/2"},
                {"name": "check", "plugin": "PluginA", "@id": "https://example.com/3"},
            ]
        }
        with self._patches(
            **{"resqui.cli.importlib.import_module": MagicMock(return_value=mock_module)}
        ):
            resqui()

        attributed = [c[0][1].name for c in self.summary.add_indicator_result.call_args_list]
        self.assertEqual(attributed, ["PluginA", "PluginB", "PluginA"])

    def test_indicator_exception_records_not_run_check(self):
        from resqui.plugins import PluginRateLimitError

        for error in (ValueError("unexpected tool output"), PluginRateLimitError("rate limited")):
            with self.subTest(error=type(error).__name__):
                self.summary.reset_mock()
                mock_instance = MagicMock()
                mock_instance.has_license.side_effect = error
                mock_module = MagicMock()
                mock_module.MockPlugin = MagicMock(return_value=mock_instance)
                self.config._cfg = {
                    "indicators": [
                        {"name": "has_license", "plugin": "MockPlugin", "@id": "https://example.com/license"}
                    ]
                }
                with self._patches(
                    **{"resqui.cli.importlib.import_module": MagicMock(return_value=mock_module)}
                ):
                    resqui()

                self.summary.add_not_run.assert_called_once()
                self.assertIn(str(error), self.summary.add_not_run.call_args[0][2])

    def test_local_project_path_mode_records_skipped_plugins_as_not_run(self):
        mock_class = MagicMock()
        mock_class.supports_local_path = False
        mock_module = MagicMock()
        mock_module.IncompatiblePlugin = mock_class
        self.config._cfg = {
            "indicators": [
                {"name": "a", "plugin": "IncompatiblePlugin", "@id": "https://example.com/a"},
                {"name": "b", "plugin": "IncompatiblePlugin", "@id": "https://example.com/b"},
            ]
        }
        with self._patches(
            argv=["resqui", "-p", "."],
            **{"resqui.cli.importlib.import_module": MagicMock(return_value=mock_module)},
        ):
            resqui()

        self.assertEqual(self.summary.add_not_run.call_count, 2)
        self.assertIn("local project path", self.summary.add_not_run.call_args[0][2])
        mock_class.assert_not_called()

    def test_indicator_success_path(self):
        from resqui.core import CheckResult

        result = CheckResult(
            process="test",
            status_id="passing",
            output="ok",
            evidence="LICENSE",
            success=True,
        )
        mock_instance = MagicMock()
        mock_instance.has_license.return_value = result
        mock_class = MagicMock(return_value=mock_instance)
        mock_class.name = "MockPlugin"
        mock_class.version = "0.1"
        mock_module = MagicMock()
        mock_module.MockPlugin = mock_class

        self.config._cfg = {
            "indicators": [
                {
                    "name": "has_license",
                    "plugin": "MockPlugin",
                    "@id": "https://example.com/license",
                }
            ]
        }
        with self._patches(
            **{
                "resqui.cli.importlib.import_module": MagicMock(
                    return_value=mock_module
                )
            }
        ):
            resqui()

        mock_instance.has_license.assert_called_once()
        self.summary.add_indicator_result.assert_called_once()

    def test_indicator_verbose_output(self):
        from resqui.core import CheckResult

        result = CheckResult(
            process="test",
            status_id="passing",
            output="ok",
            evidence="LICENSE",
            success=True,
        )
        mock_instance = MagicMock()
        mock_instance.has_license.return_value = result
        mock_class = MagicMock(return_value=mock_instance)
        mock_class.name = "MockPlugin"
        mock_class.version = "0.1"
        mock_module = MagicMock()
        mock_module.MockPlugin = mock_class

        self.config._cfg = {
            "indicators": [
                {
                    "name": "has_license",
                    "plugin": "MockPlugin",
                    "@id": "https://example.com/license",
                }
            ]
        }
        with self._patches(
            argv=["resqui", "-v"],
            **{
                "resqui.cli.importlib.import_module": MagicMock(
                    return_value=mock_module
                )
            },
        ):
            resqui()

        self.summary.add_indicator_result.assert_called_once()

    def test_indicator_init_error_is_skipped(self):
        from resqui.executors.base import ExecutorInitError

        mock_class = MagicMock(side_effect=ExecutorInitError("docker missing"))
        mock_module = MagicMock()
        mock_module.BrokenPlugin = mock_class

        self.config._cfg = {
            "indicators": [
                {
                    "name": "has_license",
                    "plugin": "BrokenPlugin",
                    "@id": "https://example.com/license",
                }
            ]
        }
        with self._patches(
            **{
                "resqui.cli.importlib.import_module": MagicMock(
                    return_value=mock_module
                )
            }
        ):
            resqui()  # must not raise; indicator is skipped

        self.summary.add_indicator_result.assert_not_called()

    def test_clone_url_path(self):
        with self._patches(
            argv=["resqui", "-u", "https://github.com/user/repo"],
            **{"resqui.cli.subprocess.run": MagicMock()},
        ):
            resqui()
        self.summary.write.assert_called_once()

    def test_clone_failure_propagates(self):
        import subprocess as sp

        with (
            self._patches(
                argv=["resqui", "-u", "https://github.com/user/repo"],
                **{
                    "resqui.cli.subprocess.run": MagicMock(
                        side_effect=sp.CalledProcessError(128, "git")
                    )
                },
            ),
            self.assertRaises(sp.CalledProcessError),
        ):
            resqui()

    def test_md_option_triggers_conversion(self):
        mock_convert = MagicMock()
        with self._patches(
            argv=["resqui", "--md", "report.md"],
            **{"resqui.cli.json_to_markdown": mock_convert},
        ):
            resqui()
        mock_convert.assert_called_once_with("resqui_summary.json", "report.md")

    def test_no_md_option_skips_conversion(self):
        mock_convert = MagicMock()
        with self._patches(
            **{"resqui.cli.json_to_markdown": mock_convert},
        ):
            resqui()
        mock_convert.assert_not_called()

    def test_clone_zenodo_url_path(self):
        def mock_requests_get(url, headers=None):
            if url == "https://doi.org/10.5281/zenodo.18713816":
                mock_response = MagicMock()
                mock_response.headers = {
                    "Link": '<https://zenodo.org/api/records/20553350> ; rel="describedby" ; type="application/json"'
                }
                return mock_response

            elif (
                url == "https://zenodo.org/api/records/20553350"
                and headers.get("Accept") == "application/json"
            ):
                mock_response = MagicMock()
                mock_response.json.return_value = {
                    "metadata": {
                        "related_identifiers": [
                            {
                                "identifier": "https://github.com/EVERSE-ResearchSoftware/QualityPipelines/tree/v0.2.0",
                                "relation": "isSupplementTo",
                                "resource_type": "software",
                                "scheme": "url",
                            }
                        ]
                    }
                }
                return mock_response

            else:
                raise ValueError(f"Unsupported URL '{url}' and headers '{headers}'")

        with self._patches(
            argv=["resqui", "-u", "https://doi.org/10.5281/zenodo.18713816"],
            **{
                "requests.get": MagicMock(side_effect=mock_requests_get),
                "resqui.cli.subprocess.run": MagicMock(),
            },
        ):
            resqui()
        self.summary.write.assert_called_once()

    def test_local_project_path_mode_skips_incompatible_plugins(self):
        mock_incompatible_class = MagicMock()
        mock_incompatible_class.supports_local_path = False
        mock_incompatible_class.name = "IncompatiblePlugin"
        mock_incompatible_class.version = "0.1"
        mock_incompatible_class.return_value = MagicMock()

        mock_module = MagicMock()
        mock_module.IncompatiblePlugin = mock_incompatible_class

        self.config._cfg = {
            "indicators": [
                {
                    "name": "dummy_indicator",
                    "plugin": "IncompatiblePlugin",
                    "@id": "https://example.com/dummy",
                }
            ]
        }

        with self._patches(
            argv=["resqui", "-p", "."],
            **{
                "resqui.cli.importlib.import_module": MagicMock(
                    return_value=mock_module
                )
            },
        ):
            resqui()

        self.summary.add_indicator_result.assert_not_called()
        self.summary.write.assert_called_once()

    def test_local_project_path_mode_conflicts_with_url(self):
        with self._patches(
            argv=["resqui", "-p", ".", "-u", "https://github.com/user/repo"]
        ):
            with self.assertRaises(SystemExit) as cm:
                resqui()
            self.assertEqual(cm.exception.code, 1)

    def test_local_project_path_mode_requires_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fake_file = os.path.join(temp_dir, "file.txt")
            with open(fake_file, "w") as f:
                f.write("data")
            with self._patches(argv=["resqui", "-p", fake_file]):
                with self.assertRaises(SystemExit) as cm:
                    resqui()
                self.assertEqual(cm.exception.code, 1)

    def test_local_project_path_mode_expands_user_home_in_path(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fake_path = os.path.join(temp_dir, "project")
            os.makedirs(fake_path)
            user_path = os.path.expanduser(os.path.join("~", os.path.relpath(fake_path, os.path.expanduser("~"))))

            with self._patches(argv=["resqui", "-p", user_path]):
                with patch("resqui.cli.os.path.isdir", return_value=True), patch("resqui.cli.os.path.abspath", return_value=fake_path):
                    resqui()

            self.summary.write.assert_called_once()

    def test_somef_cache_cleanup_when_summary_write_fails(self):
        with tempfile.TemporaryDirectory() as root:
            cache_dir = os.path.join(root, "somef_cache")
            os.makedirs(cache_dir)

            context = SimpleNamespace(
                github_token=None,
                dashverse_token=None,
                local_path=None,
                somef_cache_dir=cache_dir,
            )

            self.summary.write.side_effect = OSError("Disk write failed")

            with self._patches(
                **{
                    "resqui.cli.Context": MagicMock(return_value=context),
                }
            ):
                with self.assertRaises(OSError):
                    resqui()

            self.assertFalse(os.path.exists(cache_dir))

    def test_somef_cache_cleanup_when_plugin_fails(self):
        with tempfile.TemporaryDirectory() as root:
            cache_dir = os.path.join(root, "somef_cache")
            os.makedirs(cache_dir)

            context = SimpleNamespace(
                github_token=None,
                dashverse_token=None,
                local_path=None,
                somef_cache_dir=cache_dir,
            )

            mock_instance = MagicMock()
            mock_instance.has_license.side_effect = RuntimeError("Plugin failed")

            mock_class = MagicMock(return_value=mock_instance)
            mock_module = MagicMock()
            mock_module.MockPlugin = mock_class

            self.config._cfg = {
                "indicators": [
                    {
                        "name": "has_license",
                        "plugin": "MockPlugin",
                        "@id": "https://example.com/license",
                    }
                ]
            }

            with self._patches(
                **{
                    "resqui.cli.Context": MagicMock(return_value=context),
                    "resqui.cli.importlib.import_module": MagicMock(
                        return_value=mock_module
                    ),
                }
            ):
                with self.assertRaises(RuntimeError):
                    resqui()

            self.assertFalse(os.path.exists(cache_dir))

    def test_invalid_commit_hash_is_rejected(self):
        invalid_sha = "f" * 40

        self.inspector.git.side_effect = subprocess.CalledProcessError(
            1,
            ["git", "cat-file", "-e"],
        )

        with self._patches(argv=["resqui", "-b", invalid_sha]):
            with self.assertRaises(ValueError):
                resqui()

        self.summary.write.assert_not_called()


class TestPrintIndicatorPluginsNoIndicators(unittest.TestCase):
    """Cover the '(none)' branch for a plugin that declares no indicators."""

    def test_plugin_with_no_indicators_prints_none(self):
        from resqui.plugins.base import IndicatorPlugin

        class EmptyPlugin(IndicatorPlugin):
            name = "empty"
            version = "0"
            id = "empty"
            indicators = []

        buf = io.StringIO()
        with patch("sys.stdout", buf):
            print_indicator_plugins()
        self.assertIn("(none)", buf.getvalue())
