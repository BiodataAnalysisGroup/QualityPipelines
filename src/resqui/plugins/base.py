import os
import re

from resqui.executors.native import NativeExecutor, native_binary

VERSION_PATTERN = re.compile(r"v?\d+(\.\d+)+([-+.][0-9A-Za-z.-]+)?")


class PluginInitError(Exception):
    """Thrown if the initialisation of a plugin fails (e.g. missing GITHUB token)"""

    pass

class PluginRateLimitError(Exception):
    """Thrown if a plugin fails to assess its indicators due to rate limit issues"""
    
    pass

class IndicatorPlugin:
    """Skeleton for an Indicator Plugin"""

    name = None
    version = None
    id = None
    indicators = []
    supports_local_path = False
    requires = []

    # Native mode: when this environment variable names a command, the plugin
    # runs it instead of its Docker image (e.g. "RESQUI_RSFC_BIN").
    native_variable = None
    # Host variables the native tool must not see (a trailing * is a prefix),
    # so it behaves as in its container.
    native_env_drop = ()
    executor = None

    def native_executor(self):
        """A NativeExecutor for the command in `native_variable`, or None."""
        if not self.native_variable:
            return None
        binary = native_binary(self.native_variable)
        return NativeExecutor(binary, self.native_variable) if binary else None

    @property
    def native(self):
        return isinstance(self.executor, NativeExecutor)

    def native_env(self, **variables):
        """The host environment without `native_env_drop`, plus `variables`."""

        def dropped(key):
            return any(
                key.startswith(rule[:-1]) if rule.endswith("*") else key == rule
                for rule in self.native_env_drop
            )

        env = {key: value for key, value in os.environ.items() if not dropped(key)}
        env.update(variables)
        return env

    def record_tool_version(self, reported):
        """Record the version of a natively installed tool that actually ran.

        The report then names that version instead of the pinned one, with a
        warning (once) when they differ. Output that isn't a version (e.g. a
        source build's "devel") is recorded as "unknown".
        """
        lines = (reported or "").strip().splitlines()
        actual = lines[0].strip() if lines else ""
        if not actual or actual.lstrip("v") == str(self.version).lstrip("v"):
            return
        if not VERSION_PATTERN.fullmatch(actual):
            message = f"could not read its version (got {actual!r})"
            actual = "unknown"
        else:
            message = f"{actual} (native) differs from the pinned version {type(self).version}"
        if not getattr(self, "_version_warning_printed", False):
            print(f"⚠️  {self.name}: {message}")
            self._version_warning_printed = True
        self.version = actual
