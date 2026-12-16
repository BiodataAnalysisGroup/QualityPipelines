# EOSC Arena profiles

Two profiles for research software assessed in CI, whatever CI system builds
it (GitHub Actions, Jenkins, GitLab CI, …). They are the defaults of the
[EOSC Arena software quality action](https://github.com/BiodataAnalysisGroup/eosc-arena-software-quality-action).

| Profile | Checks | Use when |
|---|---|---|
| `eosc-arena` | 20 | Default. Every check can be met regardless of the CI system. |
| `eosc-arena-github` | 25 | The software is built, tested and published with GitHub Actions (or GitLab CI). |

```bash
resqui -C eosc-arena -t $GITHUB_TOKEN
resqui -C eosc-arena-github -t $GITHUB_TOKEN
```

Tools: RSFC, OpenSSF Scorecard and Gitleaks. All three can run without Docker;
see `docs/how-to/run-without-docker.md`.

Last update: 2026-12-16.

## `eosc-arena` (20 checks)

The basis is the EVERSE "prototype tools" tier (`indicators_prototype_tools.json`,
crucial and recommended indicators as defined by the EVERSE indicator-to-tier
mapping group, January 2026). The tier's CI-specific indicators move to the
GitHub profile (below), plus implemented indicators that suit software shared
for others to use:

| Dimension | Indicators |
|---|---|
| FAIRness and documentation (RSFC) | `software_has_license`, `software_has_documentation`, `requirements_specified`, `has_releases`, `versioning_standards_use`, `version_control_use`, `software_has_tests`, `software_is_containerized`, `support_issue_tracking`, `has_contribution_guidelines`, `archived_in_software_heritage` |
| Metadata (RSFC) | `persistent_and_unique_identifier`, `software_has_citation`, `descriptive_metadata`, `archived_in_scholarly_repository`, `codemeta_completeness`, `has_active_contributors` |
| Security (OpenSSF Scorecard) | `no_critical_vulnerability`, `has_no_binary_artifacts` |
| Secrets (Gitleaks) | `no_leaked_credentials` |

The metadata checks read standard files: `codemeta.json`, `CITATION.cff`,
package metadata (e.g. `pyproject.toml`) and README badges. Platform-specific
metadata files are not read, so a platform that keeps metadata in its own
format should generate `codemeta.json` or `CITATION.cff` from it.

Not included:

- `metadata_is_up_to_date` (in the prototype tier), because its tool,
  RSMetaCheck, adds a fourth Docker image.
- Pending a decision (2026-12-16), as they may not fit published models in a
  catalogue: `project_is_active` (a finished, stable model has no recent
  activity), `human_code_review_requirement` (needs reviewed pull requests on
  GitHub, which a platform can't enforce for externally authored software)
  and `dependency_management` (Dependabot or Renovate configuration). All
  three are OpenSSF Scorecard checks. To use them, copy `eosc-arena.json` to
  your own configuration (`-c`), append them, and drop `-C` (a bundled profile
  can't be extended).

## `eosc-arena-github` (25 checks)

`eosc-arena` plus five checks that only recognise evidence produced by
GitHub Actions or GitLab CI:

| Indicator | Tool | What it looks for |
|---|---|---|
| `repository_workflows` | RSFC | `.github/workflows/` or `.gitlab-ci.yml` |
| `has_ci_tests` | OpenSSF Scorecard | CI results attached to merged pull requests on GitHub |
| `has_published_package` | OpenSSF Scorecard | A GitHub/GitLab publishing workflow |
| `static_analysis_common_vulnerabilities` | OpenSSF Scorecard | SAST tools (e.g. CodeQL) run on commits, as seen by GitHub |
| `uses_tool_for_warnings_and_mistakes` | OpenSSF Scorecard | Same evidence as above |

Software built and tested by another CI (e.g. Jenkins) fails these even when
it follows the practice, so they are not in the default profile.
