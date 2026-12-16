# CLI Reference

## Synopsis

```
resqui [options]
resqui [options] -C <config_name>
resqui indicators
resqui install-tools [options] [-C <config_name>]
resqui -C detail <name>
```

`install-tools` installs the tools a configuration can run without Docker
(see [Run Without Docker](../how-to/run-without-docker.md)); `--prefix <dir>`
sets where.

`-C list` lists the bundled configurations.

## Options

| Flag | Argument | Default | Description |
|---|---|---|---|
| `-u` | `<repository_url>` | current repo | URL of the repository to assess. If omitted, resqui uses the remote URL of the current working directory. Mutually exclusive with `-p`. |
| `-p` | `<project_path>` | — | Path to a local project directory to be analyzed without requiring Git history. Mutually exclusive with `-u`. |
| `-c` | `<config_file>` | built-in default | Path to a JSON configuration file. |
| `-o` | `<output_file>` | `resqui_summary.json` | Path for the JSON-LD output report. |
| `--md` | `<markdown_report>` | — | Path for a Markdown report, generated from the JSON output after the assessment completes. |
| `-t` | `<github_token>` | — | GitHub personal access token. Required by `HowFairIs` and `OpenSSFScorecard`. |
| `-d` | `<dashverse_token>` | `$DASHVERSE_TOKEN` | DashVerse API token. When provided, the summary is uploaded after assessment; without a token the upload is skipped. |
| `-b` | `<branch>` | HEAD commit | Git branch, tag, or commit hash to assess. |
| `--fail-on` | `<outcomes>` | — | Comma-separated check outcomes (`fail`, `not_run`) that make resqui exit with code `2`, e.g. `--fail-on fail,not_run`. Use this to fail a CI job. Reports are still written and uploaded first. |
| `-v` | — | off | Verbose output: prints full evidence text for each indicator. |
| `--version` | — | — | Print the installed version and exit. |
| `--help` | — | — | Print usage and exit. |

> Note: `-u` and `-p` are mutually exclusive. Specify either a repository URL or a local project path, not both.

## Subcommands

### `indicators`

```bash
resqui indicators
```

Prints all available plugin classes, their versions, and the indicator names
they expose. Useful for discovering what can go into a configuration file.

## Markdown reports

Besides `--md`, which generates a Markdown report at the end of a `resqui`
run, an existing JSON report can be converted on its own with the
`resqui.markdown_report` module — no re-run of the assessment needed:

```bash
python -m resqui.markdown_report resqui_summary.json -o resqui_summary.md
```

This works from any `resqui` install (including from PyPI), since it only
needs the module to be importable, not a registered console script.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Assessment completed. Without `--fail-on`, indicator results never affect the exit code. |
| `1` | Fatal error (not a Git repository, clone failed, invalid `--fail-on` value, etc.) |
| `2` | Assessment completed, but at least one check has an outcome listed in `--fail-on` |

At the end of every run resqui prints `Checks: X passed, Y failed, Z not run`.
