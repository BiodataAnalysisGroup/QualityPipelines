"""
Usage:
    resqui [options]
    resqui [options] -C <config_name>
    resqui indicators
    resqui install-tools [options]
    resqui install-tools [options] -C <config_name>
    resqui -C detail <name>

Options:
    -u <repository_url>   URL of the repository to be analyzed (GitHub URLs, Zenodo DOIs and URLs accepted).
    -p <project_path>     Path to a local project directory to be analyzed without requiring Git history.
    -c <config_file>      Path to the configuration file.
    -C <config_name>, --config-name <config_name>
                           Name of a bundled configuration (e.g. smp-escience-low).
    -o <output_file>       Path to the JSON output file [default: resqui_summary.json].
    --md <markdown_report> Path to a Markdown report to also generate from the JSON output.
    -t <github_token>     GitHub API token.
    -d <dashverse_token>  DashVerse API token.
    -b <branch>           The Git branch to be checked.
    --fail-on <outcomes>  Exit with code 2 if any check has one of these comma-separated
                          outcomes: fail, not_run (e.g. --fail-on fail,not_run).
    --prefix <dir>        install-tools: directory to install into
                          [default: ~/.local/share/resqui/tools].
    -v                    Verbose output.
    --version             Show the version of the script.
    --help                Show this help message.
"""

import contextlib
import http.client
import importlib
import itertools
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from resqui.core import OUTCOMES, Context, Summary
from resqui.docopt import docopt
from resqui.executors import ExecutorInitError, NativeToolError
from resqui.markdown_report import convert as json_to_markdown
from resqui.plugins import IndicatorPlugin, PluginInitError, PluginRateLimitError
from resqui.config import Configuration, list_bundled_configurations, load_bundled_configuration
from resqui.install_tools import install_tools, tools_in_configuration
from resqui.tools import (
    ensure_list,
    indented,
    is_zenodo_url,
    project_name_from_url,
    to_https,
    zenodo_url_to_git,
    is_commit_hash,
)

from resqui.version import __version__


# Checks renamed in resqui 0.3.0 to their indicator names. Configurations
# written for 0.2.x keep working, with a deprecation warning.
RENAMED_CHECKS = {
    ("CFFConvert", "has_citation"): "software_has_citation",
    ("Gitleaks", "has_no_security_leak"): "no_leaked_credentials",
    ("HowFairIs", "has_license"): "software_has_license",
    ("OEBFAIR", "has_documentation"): "software_has_documentation",
    ("OEBFAIR", "has_license"): "software_has_license",
    ("OEBFAIR", "has_package"): "has_published_package",
    ("OEBFAIR", "unique_identifier"): "persistent_and_unique_identifier",
}


def resolve_check_name(plugin_class_name, check_name):
    """Map a check name from before resqui 0.3.0 to its current name."""
    new_name = RENAMED_CHECKS.get((plugin_class_name, check_name))
    if new_name is None:
        return check_name
    print(
        f"⚠️  '{check_name}' of {plugin_class_name} was renamed to '{new_name}'; "
        "update your configuration.",
        end=" ",
    )
    return new_name


class Spinner:
    """
    A simple spinner class to indicate progress in the console.
    Use it as a context manager.
    """

    def __init__(self, print_time=True):
        self.spinning = False
        self.spinner_thread = None
        self.start_time = time.time()
        self.print_time = print_time

    def start(self):
        self.spinning = True
        self.spinner_thread = threading.Thread(target=self._spinner)
        self.spinner_thread.start()

    def stop(self):
        self.spinning = False
        elapsed_time = time.time() - self.start_time
        if self.spinner_thread:
            self.spinner_thread.join()
        if self.print_time:
            print(f"({elapsed_time:.1f}s)", end=": ")

    def _spinner(self):
        for char in itertools.cycle("|/-\\"):
            sys.stdout.write(char)
            sys.stdout.flush()
            time.sleep(0.1)
            sys.stdout.write("\b")
            if not self.spinning:
                break

    def __enter__(self):
        if not sys.stdout.isatty():
            return self
        self.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.stop()


class GitInspector:
    def __init__(self, path="."):
        self.path = os.path.abspath(path)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.path] + list(args), text=True).strip()

    @property
    def version(self):
        return self.git("describe", "--tags", "--always")

    @property
    def project_name_from_url(self):
        return project_name_from_url(self.remote_url)

    @property
    def current_commit_hash(self):
        return self.git("rev-parse", "HEAD")

    @property
    def author(self):
        return self.git("show", "-s", "--pretty=format:%an", "HEAD")

    @property
    def email(self):
        return self.git("show", "-s", "--pretty=format:%ae", "HEAD")

    @property
    def remote_url(self):
        return self.git("config", "--get", "remote.origin.url")

    @property
    def remote_https_url(self):
        return to_https(self.remote_url)

    @property
    def is_a_git_repository(self):
        return os.path.isdir(os.path.join(self.path, ".git"))


def print_bundled_configurations():
    print("Available bundled configurations:")
    for name in list_bundled_configurations():
        print(f"  {name}")


def print_configuration_detail(name):
    cfg = load_bundled_configuration(name)
    indicators = cfg.get("indicators", [])

    print(f"Configuration: {name}")
    print("Indicators:")
    if not indicators:
        print("  (none)")
        return

    for indicator in indicators:
        print(
            f"  - {indicator.get('name')} "
            f"({indicator.get('plugin')})"
        )


def run_install_tools(args):
    """Install the native tools the configuration needs (the same configuration
    a run with these -c/-C would use) and print `export RESQUI_<TOOL>_BIN=...`
    lines on stdout, so that `eval "$(resqui install-tools ...)"` works.
    Progress goes to stderr. Exits 1 if any tool failed, after exporting the
    ones that installed."""
    try:
        with contextlib.redirect_stdout(sys.stderr):
            cfg = Configuration(args["-c"], args["--config-name"])._cfg
    except (FileNotFoundError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    tools = tools_in_configuration(cfg)
    if not tools:
        print("The configuration uses no tool that can run natively.", file=sys.stderr)
        return 0
    installed, failed = install_tools(tools, args["--prefix"])

    for variable, path in installed.items():
        print(f"export {variable}={shlex.quote(str(path))}")
    for name, error in failed.items():
        print(f"Error: could not install {name}: {error}", file=sys.stderr)
    return 1 if failed else 0


def resqui():
    args = docopt(__doc__, version=__version__)

    if args["indicators"]:
        print_indicator_plugins()
        exit(0)

    if args["install-tools"]:
        exit(run_install_tools(args))

    config_name = args["--config-name"]

    if config_name in ("list", "detail"):
        if args["-c"] is not None:
            print("Error: use either -c <path> or -C/--config-name, not both.")
            exit(1)

        if config_name == "list":
            try:
                print_bundled_configurations()
            except FileNotFoundError as e:
                print(f"Error: {e}")
                exit(1)
            exit(0)

        name = args.get("<name>")
        if not name:
            print("Error: -C detail requires a configuration name.")
            exit(1)

        try:
            print_configuration_detail(name)
        except FileNotFoundError as e:
            print(f"Error: {e}")
            exit(1)

        exit(0)

    fail_on = parse_fail_on(args["--fail-on"])

    try:
        configuration = Configuration(args["-c"], args["--config-name"])
    except (FileNotFoundError, ValueError) as e:
        print(f"Error: {e}")
        exit(1)
        
    output_file = args["-o"]
    markdown_report = args["--md"]
    url = args["-u"]
    project_path = args["-p"]
    branch = args["-b"]
    github_token = args["-t"]
    # An empty -d (e.g. an unset CI secret) counts as no token.
    dashverse_token = args["-d"] or os.environ.get("DASHVERSE_TOKEN") or None
    verbose = args["-v"]

    temp_dir = None
    local_path = None
    if project_path is not None:
        if url is not None:
            print("Error: -u and -p are mutually exclusive.")
            exit(1)
        local_path = os.path.abspath(os.path.expanduser(os.path.expandvars(project_path)))
        if not os.path.isdir(local_path):
            print(f"Error: Project path does not exist or is not a directory: {local_path}")
            exit(1)
        url = local_path
        project_name = os.path.basename(local_path.rstrip(os.sep)) or local_path
        author = "local"
        email = "local"
        software_version = "local"
        branch_hash_or_tag = branch if branch is not None else "local"
    elif url is None:
        gitinspector = GitInspector()
        if not gitinspector.is_a_git_repository:
            print(
                "Error: Not a Git repository. Either run resqui from within a repository or specify one with -u <url>"
            )
            exit(1)

        url = gitinspector.remote_https_url
        project_name = gitinspector.project_name_from_url
        author = gitinspector.author
        email = gitinspector.email
        software_version = gitinspector.version
        branch_hash_or_tag = gitinspector.current_commit_hash if branch is None else branch
    else:
        if is_zenodo_url(url):
            url, branch = zenodo_url_to_git(url)

        temp_dir = tempfile.mkdtemp()
        try:
            subprocess.run(
                ["git", "clone", url, temp_dir],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except subprocess.CalledProcessError as e:
            print(f"Error cloning {url}: {e}")
            raise
        gitinspector = GitInspector(temp_dir)

        url = gitinspector.remote_https_url
        project_name = gitinspector.project_name_from_url
        author = gitinspector.author
        email = gitinspector.email
        software_version = gitinspector.version
        branch_hash_or_tag = gitinspector.current_commit_hash if branch is None else branch

    try:
        # Local-path mode has no GitInspector/clone to validate against.
        if local_path is None and is_commit_hash(branch_hash_or_tag):
            gitinspector.git(
                "cat-file",
                "-e",
                f"{branch_hash_or_tag}^{{commit}}",
            )

            software_version = gitinspector.git(
                "describe",
                "--tags",
                "--always",
                branch_hash_or_tag,
            )

    except subprocess.CalledProcessError as exc:
        raise ValueError(
            f"Commit {branch_hash_or_tag} does not exist in the inspected repository."
        ) from exc

    finally:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)

    if github_token is not None:
        print("GitHub API token \033[92m✔\033[0m")
    else:
        print("GitHub API token \033[91m✖\033[0m")

    context = Context(
        github_token=github_token,
        dashverse_token=dashverse_token,
        local_path=local_path,
    )

    if local_path is not None:
        print(f"Project path: {local_path}")
    else:
        print(f"Repository URL: {url}")
    print(f"Project name: {project_name}")
    print(f"Author: {author}")
    print(f"Email: {email}")
    print(f"Version: {software_version}")
    print(f"Branch, tag or commit hash: {branch_hash_or_tag}")
    print("Checking indicators ...")

    summary = Summary(
        author, email, project_name, url, software_version, branch_hash_or_tag
    )
    try:
        plugin_instances = {}
        plugin_skip_reasons = {}
        for indicator in configuration._cfg["indicators"]:
            print(
                f"  {indicator['name']}/{indicator['plugin']}",
                end=" ",
            )
            sys.stdout.flush()

            base_package = __name__.rsplit(".", 1)[0]
            plugin_class_name = indicator["plugin"]
            plugin_method = resolve_check_name(plugin_class_name, indicator["name"])

            plugin_module = importlib.import_module(base_package + ".plugins")
            plugin_class = getattr(plugin_module, plugin_class_name)

            if plugin_class_name in plugin_skip_reasons:
                reason = plugin_skip_reasons[plugin_class_name]
                print(f"⚠️  {reason} (skipping its indicators)")
                summary.add_not_run(indicator, plugin_class, reason)
                continue

            if plugin_class_name not in plugin_instances:
                if context.local_path is not None and not getattr(
                    plugin_class, "supports_local_path", False
                ):
                    reason = f"{plugin_class_name} does not support local project path mode"
                    plugin_skip_reasons[plugin_class_name] = reason
                    print(f"⚠️  {reason} (skipping its indicators)")
                    summary.add_not_run(indicator, plugin_class, reason)
                    continue
                with Spinner(print_time=False):
                    try:
                        plugin_instances[plugin_class_name] = plugin_class(context)
                    except (
                        ExecutorInitError,
                        PluginInitError,
                        subprocess.CalledProcessError,
                        FileNotFoundError,  # e.g. docker is not installed
                        NativeToolError,  # an installed tool can't be started
                    ) as e:
                        reason = f"{plugin_class_name} failed to initialise: {e}"
                        plugin_skip_reasons[plugin_class_name] = reason
                        print(f"⚠️  {e} (skipping its indicators)")
                        summary.add_not_run(indicator, plugin_class, reason)
                        continue

            plugin_instance = plugin_instances[plugin_class_name]

            try:
                with Spinner():
                    results = getattr(plugin_instance, plugin_method)(url, branch_hash_or_tag)
            except (
                subprocess.CalledProcessError,
                FileNotFoundError,
                NativeToolError,
                ValueError,
                PluginRateLimitError,
            ) as e:
                print(f"\033[91m✖\033[0m {type(e).__name__}: {e}")
                summary.add_not_run(indicator, plugin_instance, f"{type(e).__name__}: {e}")
                continue

            for result in ensure_list(results):
                status = "\033[92m✔\033[0m" if result else "\033[91m✖\033[0m"
                if verbose:
                    print(indented(f"\n {result.evidence} {status}", 4), end="")
                else:
                    print(status, end=" ")

                summary.add_indicator_result(indicator, plugin_instance, result)
            print()

        summary.write(output_file)
        print(f"Summary has been written to {output_file}")

        if markdown_report is not None:
            json_to_markdown(output_file, markdown_report)
            print(f"Markdown report has been written to {markdown_report}")

        if context.dashverse_token:
            print("Publishing summary ", end="")
            sys.stdout.flush()
            try:
                summary.upload(context.dashverse_token, configuration.dashverse_url)
            except (RuntimeError, ValueError, OSError, http.client.HTTPException) as e:
                # OSError/HTTPException: e.g. an unreachable DashVERSE; the run still
                # has to report its outcomes and apply --fail-on.
                print(f"\033[91m✖\033[0m {e}")
            else:
                print("\033[92m✔\033[0m")
        else:
            print("Publishing summary skipped (no DashVerse token)")

        counts = summary.outcome_counts()
        print(f"Checks: {counts['pass']} passed, {counts['fail']} failed, {counts['not_run']} not run")
        matched = [outcome for outcome in fail_on if counts[outcome]]
        if matched:
            print(f"Failing because of checks with outcome: {', '.join(matched)}")
            exit(2)

    finally:
        somef_cache_dir = getattr(context, "somef_cache_dir", None)
        if somef_cache_dir:
            shutil.rmtree(somef_cache_dir, ignore_errors=True)


def parse_fail_on(value):
    """Parse the --fail-on option into a list of outcomes, exiting on unknown ones."""
    if value is None:
        return []
    outcomes = [outcome.strip() for outcome in value.split(",") if outcome.strip()]
    unknown = [outcome for outcome in outcomes if outcome not in OUTCOMES or outcome == "pass"]
    if unknown:
        print(f"Error: unknown --fail-on outcome(s): {', '.join(unknown)}. Use: fail, not_run")
        exit(1)
    return outcomes


def print_indicator_plugins():
    """
    Prints a list of available indicator plugins.
    """

    def subclasses(cls):
        return set(cls.__subclasses__()).union(s for c in cls.__subclasses__() for s in subclasses(c))

    for cls in sorted(subclasses(IndicatorPlugin), key=lambda c: c.__name__):
        print(f"Class: {cls.__name__}")
        for attr in ["name", "version", "id"]:
            value = getattr(cls, attr, None)
            print(f"  {attr.capitalize()}: {value}")
        indicators = getattr(cls, "indicators", [])
        print("  Indicators:")
        if indicators:
            for ind in indicators:
                print(f"    - {ind}")
        else:
            print("    (none)")
        print()
