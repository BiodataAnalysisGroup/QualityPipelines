import os
import shutil
import subprocess

from resqui.executors.base import ExecutorInitError


class NativeToolError(Exception):
    """An installed tool could not be started (e.g. built for another
    architecture: "Exec format error")."""


def native_binary(variable):
    """Return the command configured in the environment variable `variable`.

    Plugins that normally run their tool in a Docker container run it as an
    installed program instead when this variable is set (e.g.
    `RESQUI_RSFC_BIN=rsfc`). Returns None when it is unset or empty.
    """
    value = os.environ.get(variable, "").strip()
    return value or None


class NativeExecutor:
    """Runs a tool installed on the host instead of in a Docker container."""

    def __init__(self, binary, variable=None):
        path = shutil.which(binary)
        if path is None:
            source = f"{variable}={binary}" if variable else binary
            raise ExecutorInitError(f"{source}: command not found")
        self.path = path

    def run(self, command, cwd=None, env=None, check=False):
        """
        Run the tool with the arguments in `command` and return a
        CompletedProcess instance from the subprocess Python module.

        `cwd` sets the working directory, `env` replaces the environment and
        `check` raises CalledProcessError on a non-zero exit status.
        """
        try:
            return subprocess.run(
                [self.path] + list(command),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=cwd,
                env=env,
                check=check,
            )
        except OSError as e:
            raise NativeToolError(f"could not run {self.path}: {e}") from e
