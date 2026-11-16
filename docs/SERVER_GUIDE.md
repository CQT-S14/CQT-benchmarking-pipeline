# Server layout

Installation paths, runtime files and generated outputs for the NQCH and AWS roles.

## NQCH: experiments and scheduled Slack check

SSH: user `nqch-deploy`. Root: `/mnt/home/nqch-deploy/benchmarking-pipeline`.

```text
benchmarking-pipeline/
├── CQT-experiments/       One Git checkout; runs experiments and stores their outputs
├── CQT-qibocal/           Git checkout, installed editable
├── CQT-qibolab/           Git checkout, installed editable
├── envs/
│   ├── runtime/           Main environment, built by CQT-experiments/workspace
│   └── keysight/          Keysight fallback, copied from the existing vendor environment
├── platforms/            Separate calibration/platform snapshot
├── deployment_scripts/   Launcher, Slurm submission file and deployment helpers
├── config/               Runtime settings and private credentials (not in Git)
├── logs/                 Slurm stdout/stderr, submission and scheduled health logs
├── tmp/                  Temporary Ansible files and automatically generated caches
└── deployment-manifest.json  Actual source commits, recipe hashes and installed versions
```

There is no second NQCH application copy under `apps/`, and no active source checkouts
under `sources/`. Python imports Qibocal/Qibolab from the directly named checkouts.
CQT-experiments is also installed editable; its executor runs directly from that
checkout. Most numerical dependencies live inside `envs/runtime`. The Keysight fallback
is searched after the primary environment.

### What gets written where?

| Output | Path relative to the NQCH root |
| --- | --- |
| Experiment artifacts | `CQT-experiments/data/<calibration-hash>/<run-id>/` |
| Calibration snapshots | `CQT-experiments/data/calibrations/<calibration-hash>/` |
| Application execution log | `CQT-experiments/logs/runscripts.log` |
| Current run identifier | `CQT-experiments/current_run_id.json` |
| Slurm stdout/stderr | `logs/slurm_sinq20_dev_<job-id>.out` / `.err` |
| Submission/health logs | `logs/submission.log`, `logs/health.log` |

Experiment outputs and application logs reside in the CQT-experiments checkout. NQCH pip
download caching is disabled. Dependency installation uses the workspace recipe and
compatibility matrix rather than a deployed requirements folder.

### Activation and private configuration

NQCH activation is the boolean `enabled` in `config/runtime.json`. The start playbook
sets it to true and installs the two scheduled cron entries. The stop playbook removes
those entries and sets it to false. The launcher checks this setting before normal
submit, execute and health actions; an explicit manual `--trial` bypasses it. Setting
false does not cancel an already running experiment or stop the separate AWS reporter.
NQCH has no state/ directory.

The generated database-client configuration is now `config/qibo-client.json`, selected
by the launcher's `QIBO_CLIENT_CONFIG`. It contains the API URL and token. The file is
server-local, mode 0600, inside a mode-0700 directory; generated qibo-client.json files
are ignored by Git. The owning account and administrators can still read it. This move
does not encrypt the token or eliminate the client's saved copy of credentials.

Matplotlib writes automatically generated font information under `tmp/matplotlib`. It
can create these files when experiment programs import Matplotlib, including
version_extractor, even without drawing a plot. The final benchmarking PDF is generated
on AWS. Other NQCH application cache variables also point into tmp/; there is no
top-level cache/ directory. Pip download caching remains disabled. Ansible uses
tmp/ansible for temporary task files and tmp/ansible-async if needed.

`deployment_scripts/run submit` submits Slurm. Slurm calls `deployment_scripts/run
execute`, which starts `CQT-experiments/scripts/scripts_executor.py`. The launcher
selects the isolated runtime, credentials and platform snapshot. The daily health action
stays a separate scheduled Slack check.

### Scripts installed on NQCH

The `deployment_scripts/` folder contains only:

| File | Purpose |
| --- | --- |
| run | Selects the environment and configuration, then invokes runtime.py |
| run.sbatch | Slurm submission settings and experiment entry command |
| runtime.py | Submission, experiment entry and scheduled Slack health actions |
| verify_workspace.py | Installation checks for editables, matrix pins and fallback |
| manifest.py | Records actual code/package versions and configuration hashes |

The common Ansible role installs only runtime.py, manifest.py and the shared launcher.
The experiments role installs NQCH verification and Slurm files; the reporting role
installs reporting preparation and Git authentication helpers on AWS.
Reporting-only helpers are not installed on NQCH.

## AWS: database watcher, report generation and publication

SSH: `cqt-ale-server-benchmarking`, user `benchmarking`. Root:
`/home/benchmarking/benchmarking-pipeline`. Its helpers also use `deployment_scripts/`;
the remaining layout is:

| Folder/file | Purpose |
| --- | --- |
| `sources/CQT-reporting-<commit>/` | Pinned reporting Git checkout |
| `apps/CQT-reporting/` | Reporting working copy: downloads, renders and compiles PDFs |
| `envs/runtime/` | Reporting Python environment |
| `publishing/` | Git working tree for `gh-pages` |
| `deployment_scripts/` | Launcher, orchestration and deployment helpers |
| `config/credentials.env` | Private database/publishing credentials |
| `state/last-seen.json` | Most recently handled run/calibration pair |
| `state/reporting.lock` | Prevents duplicate reporter processes |
| `logs/reporting.log` | Reporting screen output |
| `deployment-manifest.json` | Actual code/package versions |

The named screen `cqt-benchmarking-ansible` polls the database every minute. Application
outputs include `apps/CQT-reporting/data/`, `report.tex`, `report.pdf`, `build/`,
`reports/` and `logs/pdflatex.log`.

The reporter starts and publishes using its own configuration, state and credentials.
No legacy wrapper, publishing-handover receipt or checksum file is required.
