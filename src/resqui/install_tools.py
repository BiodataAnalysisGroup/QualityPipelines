"""Install the tools resqui can run natively (RESQUI_<TOOL>_BIN), at the
versions its plugins pin, into one directory.

- RSFC: `uv tool install` in its own Python 3.12 environment (RSFC requires
  Python <3.13), with SOMEF's `somef` command exposed and NLTK's WordNet data
  inside that environment. uv's Python goes under the prefix too, so the
  directory is self-contained (it can be copied or cached as a whole).
- OpenSSF Scorecard and Gitleaks: release binaries from GitHub, checked
  against the checksum file published with each release.
"""

import hashlib
import io
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

RSFC_PYTHON = "3.12"
DEFAULT_PREFIX = Path("~/.local/share/resqui/tools")

# Plugins whose tool install-tools can install, in install order. Each reads
# its command from its `native_variable` (e.g. RESQUI_RSFC_BIN).
NATIVE_TOOLS = ("RSFC", "OpenSSFScorecard", "Gitleaks")


class InstallError(Exception):
    """Raised when a tool cannot be installed."""


def tools_in_configuration(cfg):
    """The native-capable plugins a configuration uses, in a fixed order."""
    used = {indicator.get("plugin") for indicator in cfg.get("indicators", [])}
    return [name for name in NATIVE_TOOLS if name in used]


def _platform():
    system = {"linux": "linux", "darwin": "darwin"}.get(sys.platform)
    machine = platform.machine().lower()
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine)
    if system is None or arch is None:
        raise InstallError(f"unsupported platform: {sys.platform}/{machine}")
    return system, arch


def _download(url):
    with urllib.request.urlopen(url, timeout=120) as response:
        return response.read()


def _verify(data, asset, checksums):
    """Check `data` against the line for `asset` in a sha256 checksum file."""
    for line in checksums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == asset:
            if hashlib.sha256(data).hexdigest() != parts[0].lower():
                raise InstallError(f"checksum mismatch for {asset}")
            return
    raise InstallError(f"{asset} is not listed in its release's checksum file")


def install_release_binary(repo, tag, asset, checksums_asset, member, bin_dir):
    """Download a release tarball, verify it and extract one binary."""
    base = f"https://github.com/{repo}/releases/download/{tag}/"
    print(f"Downloading {base}{asset}", file=sys.stderr)
    data = _download(base + asset)
    _verify(data, asset, _download(base + checksums_asset).decode())

    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        try:
            content = archive.extractfile(member)
        except KeyError:
            content = None
        if content is None:
            raise InstallError(f"{asset} has no file named {member}")
        target = Path(bin_dir) / member
        target.parent.mkdir(parents=True, exist_ok=True)
        # Write next to the target, then rename: a running copy of the old
        # binary is not overwritten ("Text file busy"), and an interrupted
        # download leaves no half-written tool behind.
        partial = target.with_name(f".{member}.partial")
        partial.write_bytes(content.read())
    partial.chmod(0o755)
    os.replace(partial, target)
    return target


def install_scorecard(version, bin_dir):
    system, arch = _platform()
    number = version.lstrip("v")
    return install_release_binary(
        "ossf/scorecard",
        f"v{number}",
        f"scorecard_{number}_{system}_{arch}.tar.gz",
        "scorecard_checksums.txt",
        "scorecard",
        bin_dir,
    )


def install_gitleaks(version, bin_dir):
    system, arch = _platform()
    number = version.lstrip("v")
    arch = "x64" if arch == "amd64" else arch
    return install_release_binary(
        "gitleaks/gitleaks",
        f"v{number}",
        f"gitleaks_{number}_{system}_{arch}.tar.gz",
        f"gitleaks_{number}_checksums.txt",
        "gitleaks",
        bin_dir,
    )


def find_uv():
    """uv on PATH, else next to this Python (e.g. `pip install uv` in a venv)."""
    found = shutil.which("uv")
    if found:
        return found
    beside = Path(sys.executable).parent / "uv"
    if beside.is_file():
        return str(beside)
    raise InstallError("RSFC needs uv to install it; install uv (e.g. `pip install uv`)")


def install_rsfc(version, prefix, bin_dir):
    uv = find_uv()
    tool_dir = Path(prefix) / "uv-tools"
    env = dict(
        os.environ,
        UV_TOOL_DIR=str(tool_dir),
        UV_TOOL_BIN_DIR=str(bin_dir),
        UV_PYTHON_INSTALL_DIR=str(Path(prefix) / "python"),
    )
    print(f"Installing rsfc=={version} with uv (Python {RSFC_PYTHON})", file=sys.stderr)
    subprocess.run(
        [
            uv, "tool", "install", "--force",
            "--python", RSFC_PYTHON,
            # RSFC runs the `somef` command itself.
            "--with-executables-from", "somef",
            f"rsfc=={version}",
        ],
        env=env,
        check=True,
        stdout=sys.stderr,
    )
    # NLTK finds data in <environment>/nltk_data without any configuration.
    environment = tool_dir / "rsfc"
    subprocess.run(
        [
            str(environment / "bin" / "python"), "-m", "nltk.downloader",
            "-d", str(environment / "nltk_data"), "wordnet",
        ],
        check=True,
        stdout=sys.stderr,
    )
    return Path(bin_dir) / "rsfc"


def install_tools(tool_names, prefix):
    """Install the given tools under `prefix`.

    Returns ({variable: path} for the tools installed, {name: error} for the
    ones that failed); one failure doesn't stop the others.
    """
    from resqui import plugins

    prefix = Path(prefix).expanduser().resolve()
    bin_dir = prefix / "bin"
    installers = {
        "RSFC": lambda version: install_rsfc(version, prefix, bin_dir),
        "OpenSSFScorecard": lambda version: install_scorecard(version, bin_dir),
        "Gitleaks": lambda version: install_gitleaks(version, bin_dir),
    }
    installed, failed = {}, {}
    for name in tool_names:
        plugin = getattr(plugins, name)
        try:
            installed[plugin.native_variable] = installers[name](plugin.version)
        except (InstallError, subprocess.CalledProcessError, OSError) as e:
            failed[name] = e
    return installed, failed
