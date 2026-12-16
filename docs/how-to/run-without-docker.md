# Run Without Docker

By default, resqui runs RSFC, OpenSSF Scorecard and Gitleaks as Docker
containers, pulling the image version it pins. In CI systems where Docker is
unavailable or unwelcome (e.g. a job that itself runs in a container), you can
install these tools yourself and tell resqui to run them directly.

## Switch a tool to native mode

Set one environment variable per tool, to a command name or a path:

| Variable | Tool | Pinned version |
|---|---|---|
| `RESQUI_RSFC_BIN` | RSFC | see `RSFC.version` in `plugins/rsfc.py` |
| `RESQUI_SCORECARD_BIN` | OpenSSF Scorecard | see `OpenSSFScorecard.version` |
| `RESQUI_GITLEAKS_BIN` | Gitleaks | see `Gitleaks.version` |

`resqui indicators` prints each plugin's pinned version.

```bash
export RESQUI_RSFC_BIN=rsfc RESQUI_SCORECARD_BIN=scorecard RESQUI_GITLEAKS_BIN=gitleaks
resqui -C eosc-arena -t $GITHUB_TOKEN
```

Tools without a variable keep running in Docker. Native mode is never chosen
automatically, even when a tool happens to be on `PATH`.

- **Command not found:** if the variable names a command that can't be found,
  that tool's checks are reported as *not run*, with the variable named in the
  reason. resqui does not fall back to Docker.
- **Version differs from the pin:** resqui prints a warning and records the
  version that actually ran in the report.

## Install the tools

`resqui install-tools` installs the tools a configuration needs, at the
versions resqui pins, into one directory, and prints the variables to set:

```bash
pip install uv          # needed for RSFC
eval "$(resqui install-tools -C eosc-arena --prefix /opt/resqui-tools)"
resqui -C eosc-arena -t $GITHUB_TOKEN
```

- It installs what a run with the same `-c`/`-C` uses; without either, the
  tools of the default configuration (Scorecard and Gitleaks).
- If a tool fails to install, the others are still installed and exported,
  and the command exits 1.
- `--prefix` defaults to `~/.local/share/resqui/tools`. The commands end up in
  `<prefix>/bin`, so a container image can set `RESQUI_RSFC_BIN=<prefix>/bin/rsfc`
  and so on with `ENV`, without `eval`. Everything, including the Python uv
  downloads for RSFC, stays under the prefix.
- Progress goes to stderr; stdout has only the `export` lines.
- RSFC is installed with [uv](https://docs.astral.sh/uv/) (from `PATH`, or
  next to resqui's Python after `pip install uv`), because it requires Python
  `>=3.11,<3.13` whatever Python runs resqui. uv downloads that Python itself.
- Scorecard and Gitleaks are downloaded from their GitHub releases and checked
  against the checksum file published with each release.
- If downloads fail with `unable to get local issuer certificate`, the Python
  that uv downloaded doesn't find your system's certificates; set
  `SSL_CERT_FILE` (e.g. to `/etc/ssl/certs/ca-certificates.crt`).

### By hand

What `install-tools` does, for a custom setup:

```bash
# RSFC: its own Python 3.12; RSFC runs `somef` itself, so expose it too
UV_TOOL_DIR=/opt/t/uv-tools UV_TOOL_BIN_DIR=/opt/t/bin UV_PYTHON_INSTALL_DIR=/opt/t/python \
  uv tool install --python 3.12 --with-executables-from somef rsfc==0.2.3
# NLTK's WordNet data, inside RSFC's environment (found there without configuration)
/opt/t/uv-tools/rsfc/bin/python -m nltk.downloader -d /opt/t/uv-tools/rsfc/nltk_data wordnet

# Scorecard and Gitleaks: release binaries, verified against the checksum files
v=5.6.0
curl -fsSLO https://github.com/ossf/scorecard/releases/download/v$v/scorecard_${v}_linux_amd64.tar.gz
curl -fsSLO https://github.com/ossf/scorecard/releases/download/v$v/scorecard_checksums.txt
sha256sum --check --ignore-missing scorecard_checksums.txt
tar xzf scorecard_${v}_linux_amd64.tar.gz -C /opt/t/bin scorecard

v=8.24.2
curl -fsSLO https://github.com/gitleaks/gitleaks/releases/download/v$v/gitleaks_${v}_linux_x64.tar.gz
curl -fsSLO https://github.com/gitleaks/gitleaks/releases/download/v$v/gitleaks_${v}_checksums.txt
sha256sum --check --ignore-missing gitleaks_${v}_checksums.txt
tar xzf gitleaks_${v}_linux_x64.tar.gz -C /opt/t/bin gitleaks
```

Without the WordNet data RSFC fails with `Resource wordnet not found`.
RSFC also runs the `somef` command by name; resqui puts the directory of the
real `rsfc` executable (RSFC's environment, which has `somef`) first on its
`PATH`, so an absolute `RESQUI_RSFC_BIN` works too.

Scorecard reads the GitHub token from `GITHUB_TOKEN`, which resqui sets from
`-t` for the native run. Host variables a tool's container would never see
are removed for the native run: `GITHUB_AUTH_TOKEN`, `GH_TOKEN`,
`GH_AUTH_TOKEN` and `GITHUB_APP_*` for Scorecard; `GITLEAKS_*` and `GIT_*`
for Gitleaks, which also ignores the global and system git configuration.
