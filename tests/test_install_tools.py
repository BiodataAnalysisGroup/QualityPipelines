"""`resqui install-tools`: downloads, uv and the CLI are faked."""

import contextlib
import hashlib
import io
import os
import stat
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from resqui import install_tools as it
from resqui.cli import resqui
from resqui.config import DEFAULT_CONFIG
from resqui.plugins import Gitleaks, OpenSSFScorecard, RSFC


def tarball(files):
    """A .tar.gz in memory with {name: bytes}."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class TestToolsInConfiguration(unittest.TestCase):
    def test_the_default_configuration(self):
        self.assertEqual(it.tools_in_configuration(DEFAULT_CONFIG), ["OpenSSFScorecard", "Gitleaks"])

    def test_only_the_tools_a_configuration_uses(self):
        cfg = {"indicators": [{"plugin": "HowFairIs"}, {"plugin": "Gitleaks"}, {"plugin": "RSFC"}]}
        self.assertEqual(it.tools_in_configuration(cfg), ["RSFC", "Gitleaks"])
        self.assertEqual(it.tools_in_configuration({"indicators": [{"plugin": "CFFConvert"}]}), [])


class TestReleaseBinary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.archive = tarball({"README.md": b"readme", "scorecard": b"#!/bin/sh\n"})
        self.sums = f"{hashlib.sha256(self.archive).hexdigest()}  sc.tar.gz\n"

    def _download(self, url):
        return self.archive if url.endswith("sc.tar.gz") else self.sums.encode()

    def test_verified_binary_is_extracted_and_executable(self):
        with patch.object(it, "_download", side_effect=self._download), contextlib.redirect_stderr(io.StringIO()):
            path = it.install_release_binary("o/r", "v1", "sc.tar.gz", "sums.txt", "scorecard", self.tmp.name)
        self.assertEqual(path, Path(self.tmp.name) / "scorecard")
        self.assertEqual(path.read_bytes(), b"#!/bin/sh\n")
        self.assertTrue(path.stat().st_mode & stat.S_IXUSR)
        self.assertEqual(os.listdir(self.tmp.name), ["scorecard"])  # no .partial left

    def test_checksum_mismatch_installs_nothing(self):
        self.sums = "0" * 64 + "  sc.tar.gz\n"
        with patch.object(it, "_download", side_effect=self._download), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(it.InstallError, "checksum mismatch"):
                it.install_release_binary("o/r", "v1", "sc.tar.gz", "sums.txt", "scorecard", self.tmp.name)
        self.assertFalse((Path(self.tmp.name) / "scorecard").exists())

    def test_asset_missing_from_checksum_file(self):
        self.sums = "abc  other.tar.gz\n"
        with patch.object(it, "_download", side_effect=self._download), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(it.InstallError, "not listed"):
                it.install_release_binary("o/r", "v1", "sc.tar.gz", "sums.txt", "scorecard", self.tmp.name)

    def test_member_missing_from_archive(self):
        with patch.object(it, "_download", side_effect=self._download), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(it.InstallError, "no file named gitleaks"):
                it.install_release_binary("o/r", "v1", "sc.tar.gz", "sums.txt", "gitleaks", self.tmp.name)


class TestReleaseAssetNames(unittest.TestCase):
    def _call(self, installer, version, arch):
        with patch.object(it, "_platform", return_value=("linux", arch)), patch.object(
            it, "install_release_binary", return_value="path"
        ) as install:
            installer(version, "/bin-dir")
        return install.call_args[0]

    def test_scorecard(self):
        self.assertEqual(
            self._call(it.install_scorecard, "v5.6.0", "amd64"),
            ("ossf/scorecard", "v5.6.0", "scorecard_5.6.0_linux_amd64.tar.gz",
             "scorecard_checksums.txt", "scorecard", "/bin-dir"),
        )

    def test_gitleaks_names_amd64_x64(self):
        self.assertEqual(
            self._call(it.install_gitleaks, "8.24.2", "amd64"),
            ("gitleaks/gitleaks", "v8.24.2", "gitleaks_8.24.2_linux_x64.tar.gz",
             "gitleaks_8.24.2_checksums.txt", "gitleaks", "/bin-dir"),
        )
        self.assertEqual(self._call(it.install_gitleaks, "8.24.2", "arm64")[2], "gitleaks_8.24.2_linux_arm64.tar.gz")

    def test_unsupported_platform(self):
        with patch.object(it.sys, "platform", "win32"):
            with self.assertRaisesRegex(it.InstallError, "unsupported platform"):
                it._platform()


class TestRSFC(unittest.TestCase):
    def test_uv_installs_rsfc_and_wordnet_into_the_prefix(self):
        with tempfile.TemporaryDirectory() as prefix, patch.object(it, "find_uv", return_value="/x/uv"), patch.object(
            it.subprocess, "run"
        ) as run, contextlib.redirect_stderr(io.StringIO()):
            path = it.install_rsfc("0.2.3", prefix, f"{prefix}/bin")

            install, wordnet = (call.args[0] for call in run.call_args_list)
            env = run.call_args_list[0].kwargs["env"]
            self.assertEqual(path, Path(prefix) / "bin" / "rsfc")
            self.assertEqual(install[:3], ["/x/uv", "tool", "install"])
            self.assertIn("--with-executables-from", install)
            self.assertEqual(install[install.index("--python") + 1], "3.12")
            self.assertEqual(install[-1], "rsfc==0.2.3")
            self.assertEqual(env["UV_TOOL_DIR"], f"{prefix}/uv-tools")
            self.assertEqual(env["UV_TOOL_BIN_DIR"], f"{prefix}/bin")
            self.assertEqual(env["UV_PYTHON_INSTALL_DIR"], f"{prefix}/python")
            self.assertEqual(wordnet[0], f"{prefix}/uv-tools/rsfc/bin/python")
            self.assertEqual(wordnet[-3:], ["-d", f"{prefix}/uv-tools/rsfc/nltk_data", "wordnet"])

    def test_missing_uv(self):
        with patch.object(it.shutil, "which", return_value=None), patch.object(
            it.sys, "executable", "/nonexistent/python"
        ):
            with self.assertRaisesRegex(it.InstallError, "needs uv"):
                it.find_uv()


class TestInstallTools(unittest.TestCase):
    def test_installs_at_the_pinned_versions(self):
        with patch.object(it, "install_rsfc", return_value="r") as rsfc, patch.object(
            it, "install_scorecard", return_value="s"
        ) as scorecard, patch.object(it, "install_gitleaks", return_value="g") as gitleaks:
            installed, failed = it.install_tools(["RSFC", "OpenSSFScorecard", "Gitleaks"], "/opt/t")
        self.assertEqual(
            installed,
            {"RESQUI_RSFC_BIN": "r", "RESQUI_SCORECARD_BIN": "s", "RESQUI_GITLEAKS_BIN": "g"},
        )
        self.assertEqual(failed, {})
        self.assertEqual(rsfc.call_args[0][0], RSFC.version)
        self.assertEqual(scorecard.call_args[0][0], OpenSSFScorecard.version)
        self.assertEqual(gitleaks.call_args[0][0], Gitleaks.version)
        self.assertEqual(gitleaks.call_args[0][1], Path("/opt/t/bin"))


    def test_one_failure_does_not_stop_the_others(self):
        error = it.InstallError("checksum mismatch for scorecard.tar.gz")
        with patch.object(it, "install_rsfc", return_value="r"), patch.object(
            it, "install_scorecard", side_effect=error
        ), patch.object(it, "install_gitleaks", return_value="g"):
            installed, failed = it.install_tools(["RSFC", "OpenSSFScorecard", "Gitleaks"], "/opt/t")
        self.assertEqual(installed, {"RESQUI_RSFC_BIN": "r", "RESQUI_GITLEAKS_BIN": "g"})
        self.assertEqual(failed, {"OpenSSFScorecard": error})


class TestInstallToolsCommand(unittest.TestCase):
    def _run(self, argv, **patches):
        out, err = io.StringIO(), io.StringIO()
        with patch("sys.argv", ["resqui", *argv]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                resqui()
        return cm.exception.code, out.getvalue(), err.getvalue()

    def test_prints_only_exports_on_stdout(self):
        installed = {"RESQUI_RSFC_BIN": Path("/opt/t/bin/rsfc"), "RESQUI_GITLEAKS_BIN": Path("/opt/my tools/gitleaks")}
        with patch("resqui.cli.install_tools", return_value=(installed, {})) as install:
            code, out, err = self._run(["install-tools", "-C", "eosc-arena", "--prefix", "/opt/t"])
        self.assertEqual(code, 0)
        self.assertEqual(
            out,
            "export RESQUI_RSFC_BIN=/opt/t/bin/rsfc\nexport RESQUI_GITLEAKS_BIN='/opt/my tools/gitleaks'\n",
        )
        self.assertIn("Loading bundled configuration 'eosc-arena'", err)
        self.assertEqual(install.call_args[0], (["RSFC", "OpenSSFScorecard", "Gitleaks"], "/opt/t"))

    def test_without_configuration_the_tools_of_the_default_run(self):
        with patch("resqui.cli.install_tools", return_value=({}, {})) as install:
            code, _, _ = self._run(["install-tools"])
        self.assertEqual(code, 0)
        self.assertEqual(install.call_args[0][0], ["OpenSSFScorecard", "Gitleaks"])
        self.assertEqual(install.call_args[0][1], "~/.local/share/resqui/tools")

    def test_partial_failure_exports_what_installed_and_exits_1(self):
        result = (
            {"RESQUI_GITLEAKS_BIN": Path("/t/bin/gitleaks")},
            {"OpenSSFScorecard": it.InstallError("checksum mismatch for x")},
        )
        with patch("resqui.cli.install_tools", return_value=result):
            code, out, err = self._run(["install-tools"])
        self.assertEqual(code, 1)
        self.assertEqual(out, "export RESQUI_GITLEAKS_BIN=/t/bin/gitleaks\n")
        self.assertIn("could not install OpenSSFScorecard: checksum mismatch for x", err)

    def test_unknown_configuration_exits_1(self):
        code, out, err = self._run(["install-tools", "-C", "no-such-profile"])
        self.assertEqual(code, 1)
        self.assertIn("not found", err)


if __name__ == "__main__":
    unittest.main()
