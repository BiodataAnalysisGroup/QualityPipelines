# Integrate in GitHub Actions

resqui ships as a reusable GitHub Action. Add it to any repository to run
quality assessments automatically on every push.

## Prerequisites

1. Go to your repository → **Settings → Actions → General** and ensure
   "Allow all actions and reusable workflows" is selected.

2. Create an environment called **resqui** at
   `https://github.com/USER_OR_GROUP/PROJECT/settings/environments`.

3. Add a secret named `DASHVERSE_TOKEN` to that environment (obtain it from
   your DashVerse instance). Without a DashVerse token, resqui skips the
   upload and the assessment itself still runs.

## Minimal workflow

Create `.github/workflows/resqui.yml` in your repository:

```yaml
name: Run resqui

on:
  push:

jobs:
  run-resqui:
    runs-on: ubuntu-latest
    environment: resqui

    steps:
      - name: Checkout repository
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Run resqui action
        uses: EVERSE-ResearchSoftware/QualityPipelines@main
        with:
          github_token: ${{ secrets.GITHUB_TOKEN }}
          dashverse_token: ${{ secrets.DASHVERSE_TOKEN }}
```

## Using a custom configuration

Place a config file (e.g. `.resqui.json`) at the root of your repository and
pass its path to the action:

```yaml
      - name: Run resqui action
        uses: EVERSE-ResearchSoftware/QualityPipelines@main
        with:
          github_token: ${{ secrets.GITHUB_TOKEN }}
          dashverse_token: ${{ secrets.DASHVERSE_TOKEN }}
          config: .resqui.json
```

## Running the CLI directly

If you prefer managing the installation yourself:

```yaml
      - name: Install resqui
        run: pip install resqui

      - name: Run resqui
        env:
          DASHVERSE_TOKEN: ${{ secrets.DASHVERSE_TOKEN }}
        run: resqui -t ${{ secrets.GITHUB_TOKEN }}
```

## Failing the job on quality checks

By default resqui exits with `0` regardless of the results. Pass `--fail-on`
to turn check outcomes into a failing job, and `--md` to get a readable report
in the job summary:

```yaml
      - name: Run resqui
        run: resqui -t ${{ secrets.GITHUB_TOKEN }} --md resqui_summary.md --fail-on fail,not_run

      - name: Add report to job summary
        if: always()
        run: cat resqui_summary.md >> "$GITHUB_STEP_SUMMARY"
```

`fail` means an indicator was checked and not satisfied; `not_run` means the
check could not be performed (for example, a Docker-based plugin on a runner
without Docker). Each check's `outcome` field in `resqui_summary.json` carries
the same values.
