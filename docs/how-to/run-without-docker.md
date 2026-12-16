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

Install the versions resqui pins to get the same results as with Docker.

### RSFC

RSFC requires Python `>=3.11,<3.13` and calls the `somef` command itself, so
install it in its own environment and expose `somef` too. With
[uv](https://docs.astral.sh/uv/):

```bash
uv tool install --python 3.12 --with-executables-from somef rsfc==0.2.3
```

RSFC's Docker image does two setup steps at build time; do them once after
installing:

```bash
# NLTK's WordNet data, used by SOMEF to match README headers
uv tool run --from rsfc==0.2.3 --python 3.12 python -m nltk.downloader wordnet
# SOMEF's default configuration (RSFC adds the GitHub token at run time)
somef configure -a
```

Without them RSFC fails with `Resource wordnet not found`, or with
`No such file or directory: 'somef'` when `somef` isn't on `PATH`.

If downloads fail with `unable to get local issuer certificate`, the Python
that uv downloaded doesn't find your system's certificates; set
`SSL_CERT_FILE` (e.g. to `/etc/ssl/certs/ca-certificates.crt`).

### OpenSSF Scorecard and Gitleaks

Both are single binaries from their GitHub releases. Verify them against the
checksum file published with each release:

```bash
v=5.6.0
curl -fsSLO https://github.com/ossf/scorecard/releases/download/v$v/scorecard_${v}_linux_amd64.tar.gz
curl -fsSLO https://github.com/ossf/scorecard/releases/download/v$v/scorecard_checksums.txt
sha256sum --check --ignore-missing scorecard_checksums.txt
tar xzf scorecard_${v}_linux_amd64.tar.gz scorecard

v=8.24.2
curl -fsSLO https://github.com/gitleaks/gitleaks/releases/download/v$v/gitleaks_${v}_linux_x64.tar.gz
curl -fsSLO https://github.com/gitleaks/gitleaks/releases/download/v$v/gitleaks_${v}_checksums.txt
sha256sum --check --ignore-missing gitleaks_${v}_checksums.txt
tar xzf gitleaks_${v}_linux_x64.tar.gz gitleaks
```

Scorecard reads the GitHub token from `GITHUB_TOKEN`, which resqui sets from
`-t` for the native run.
