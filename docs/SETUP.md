# How this repository creates the installation

This guide describes the deployment controller, configuration inputs and server
installation tasks. Read [pipeline architecture](PIPELINE.md) for execution and data
flow, and use the [runbook](RUNBOOK.md) for operational procedures.

The **deployment controller** is the workstation running Ansible. It requires SSH access
to both target accounts and network access to NQCH, including NUS VPN access when
connecting from outside the institutional network.

## Ansible's role

Ansible runs on the deployment controller when an operator invokes a playbook. It reads
settings and credentials, connects by SSH, and creates/updates files on the two servers.
It then exits. The nightly execution is performed by cron, Slurm and the AWS Python
process; the controller and its VPN connection are not required during scheduled
execution.

A *playbook* is a list of operations. A *role* groups installation tasks for one
purpose. A *template* is a file containing placeholders that Ansible fills before
copying it. Those are installation concepts, not extra runtime services.

```mermaid
flowchart TB
    Y["Controller: config/pipeline.yml + inventory/hosts.yml"] --> A["Ansible command"]
    K["Controller: private sibling secrets file"] --> A
    T["Controller: roles, templates and files"] --> A
    A -->|SSH| N["NQCH: benchmarking-pipeline folder + two cron entries"]
    A -->|SSH| W["AWS: benchmarking-pipeline folder + reporting screen"]
```

## Repository contents

| Local path | What Ansible uses it for | Change trigger |
| --- | --- | --- |
| `ansible.cfg` | Finds the inventory and roles; keeps SSH host-key checking enabled | Controller configuration changes |
| `inventory/hosts.yml` | Selects SSH aliases/users, Python executables and the configured installation roots | Infrastructure or installation-path changes |
| `config/pipeline.yml` | NQCH branches, AWS reporting commit, schedules, message text, API URL and seed paths | Operational/application-version changes |
| `roles/common/` | Creates private directories and installs shared launchers/configuration | Deployment implementation changes |
| `roles/experiments/` | Prepares NQCH source, Python/vendor environments, platforms and Slurm script | NQCH installation implementation changes |
| `roles/reporting/` | Prepares AWS source, Python environment, report copy and publishing checkout | AWS installation implementation changes |
| `files/runtime.py` | Orchestration program copied into each server's `deployment_scripts/` | Behavior changes to submit/execute/health/watching/publishing |
| `files/prepare_reporting.py` | AWS-only deployment-time reporting copy helper | Application preparation changes |
| `files/manifest.py` | Deployment-time installed-version record writer | Audit/manifest implementation changes |
| `files/git-askpass.sh` | Supplies the GitHub token to Git on AWS without a token in its remote URL | Git authentication implementation changes |
| `roles/common/templates/run.j2` | Generates the shell launcher that loads each server's environment | Runtime environment/path handling changes |
| `roles/common/templates/runtime.json.j2` | Translates selected YAML settings into the JSON the runtime reads | Configuration interface changes |
| `roles/common/templates/credentials.env.j2` | Writes only that host's required credential values | Secret delivery implementation changes |
| `roles/experiments/templates/run.sbatch.j2` | Generates the actual Slurm batch entry point | Slurm options/log/entry-point changes |
| `requirements/*-constraints.txt` | AWS installation constraints; NQCH snapshot retained as historical evidence | Reviewed dependency changes |
| `requirements/controller.txt` | Records the Ansible-core controller baseline | Controller-version changes |
| `tests/test_runtime.py` | Offline regression checks using fake inputs/local Git | Helper behavior changes |
| `examples/secrets.example.yml` | Shows the private file's key names, without values | Credential interface changes |

NQCH checks out the configured named branches; AWS reporting retains its selected
commit. NQCH uses three directly named checkouts; AWS retains commit-suffixed reporting
source under `sources/`. The primary application repositories remain `CQT-experiments`,
`CQT-qibocal`, `CQT-qibolab`, and `CQT-reporting`; this repository does not replace
their development workflow.

## Credentials: one local source, separate server copies

Store the private YAML file outside this Git repository. The documented layout is:

```text
workspace/
├── CQT-benchmarking-pipeline/
└── cqt-benchmarking-pipeline_SECRETS.yml
```

Ansible reads the private values on the controller. The deployment templates send the
needed subset to `config/credentials.env` inside each server installation:

| Private YAML key | Server variable | Delivered to |
| --- | --- | --- |
| `cqt_api_token` | `CQT_API_TOKEN` | Both |
| `slack_notifications_webhook` | `SLACK_NOTIFICATIONS_WEBHOOK` | NQCH only |
| `github_token` | `GITHUB_TOKEN` | AWS only |

`CQT_SERVER_URL` comes from the non-secret YAML configuration. The bundled clients also
persist API configuration/token to the path selected through `QIBO_CLIENT_CONFIG`:
`config/qibo-client.json` on NQCH; the existing `state/qibo-client.json` path remains
unchanged on AWS. They do not write the original user's client file. Generated
`qibo-client.json` files are ignored by Git. These are server-local plaintext
credentials readable by the owning account and administrators; moving them into config/
does not encrypt them. The original `~/.env_user` files are left in place for the
original installation.

The local file and server credential files have mode `0600`. SSH authentication uses the
controller's SSH keys and configuration; SSH keys are not copied into the YAML. No RDS
administrator password is needed by this deployment.

From the repository root on the controller:

```sh
export CQT_PIPELINE_SECRETS="$(cd .. && pwd)/cqt-benchmarking-pipeline_SECRETS.yml"
```

The path must be absolute and outside this deployment repository. Ensure that any parent
Git repository also ignores the private file. The tracked example contains placeholders
only; SSH private keys are not part of this YAML configuration.

## Playbook responsibilities

| Playbook | Changes it makes | What it does not do |
| --- | --- | --- |
| `deploy.yml` | Creates/updates files, source checkouts and independent environments; records versions | Does not create the cron entries or screen, submit jobs, send a test message or publish a PDF; does not stop an already active deployment |
| `start.yml` | Enables the Ansible-managed entry points, adds the two NQCH cron blocks, starts the Ansible-managed AWS screen if absent | Does not immediately submit a job |
| `stop.yml` | Removes the Ansible-managed cron blocks, sets NQCH enabled=false and removes the AWS enable flag; lets the Ansible-managed reporter finish its cycle and exit | Does not cancel Slurm jobs, delete data/environments, or manage another installation |
| `trial.yml` | Performs the explicitly selected real submit/report/health action once | Does not install the recurring schedule; is not a read-only check |

## How the server files are produced

### Common setup

Ansible validates the configured roots and private-file path, then creates the private
directory structure. It renders `runtime.json`, the credential file and
`deployment_scripts/run`, and copies the helper programs. `run` sets the installation
paths, loads the credentials and selects the runtime Python interpreter.

Common configuration includes fields for both roles; the runtime uses only the fields
relevant to its chosen action. Shared helpers are installed by the common role; each
server role installs its own additional helpers.

### NQCH setup

1. Check out the three configured named branches in `CQT-experiments/`, `CQT-qibocal/`
   and `CQT-qibolab/` directly inside the NQCH deployment root. Verify their branch names.
2. Clone the existing Keysight environment into `envs/keysight` if absent.
   The original vendor environment is not modified.
3. Copy the platform repository into `platforms/` once and verify its revision.
4. Execute **CQT-experiments/workspace/setup_dev_env.sh** with
   `envs/runtime` and the Keysight fallback supplied as path settings. The recipe
   finds the three sibling checkouts and uses its existing Python 3.12 executable.
   That recipe upgrades pip/setuptools/wheel, reads its own compatibility matrix,
   installs the matrix pins, installs **all three repositories together as editable**,
   then adds the Keysight fallback. There is no separate NQCH dependency installer.
5. Verify editable locations, import origins, matrix pins and fallback order without
   importing hardware drivers. Record a successful build receipt and manifest.
6. Run experiments directly from `CQT-experiments/`. There is no NQCH `apps/`
   copy or Python source rewriting. Optional application settings select the private
   credentials and platform paths while retaining original defaults elsewhere.

A deployment refuses to overwrite an active experiment installation. Stop its schedule
and wait for jobs to finish before maintenance. The completion marker records successful
workspace installation, not a source revision lock. Code-only branch changes do not
require a fresh environment; dependency changes still need the appropriate environment
installation update.

The matrix pins selected packages, not every dependency. The manifest records what was
actually installed. `requirements/nqch-constraints.txt` is an older audit snapshot and
is **not** passed to the NQCH installer.

The platform copy is not continuously synchronised. A later deployment does not refresh
an existing snapshot automatically. See the [calibration and decommissioning
procedure](RUNBOOK.md#11-calibration-and-permanent-decommissioning) before changing
calibration files or removing the original seed resources.

### AWS setup

1. Fetch the exact reporting commit into `sources/` and verify it.
2. Prepare its writable `apps/CQT-reporting` copy, excluding old generated PDFs,
   LaTeX, logs and downloaded data from the source repository.
3. Create a Python environment with the already-installed `uv` tool. Its cache
   is under the installation root; it does not install system packages or download Python.
4. Install the application's reporting dependencies with the recorded constraints.
   Link the application's expected `.venv` path to that environment.
5. Install the Git authentication helper and prepare the separate `gh-pages`
   checkout in `publishing/`. Preparing that checkout fetches; it does not push.
6. Record the deployment manifest.

The [server guide](SERVER_GUIDE.md) explains the resulting folders and which ones
participate in execution rather than installation.

## Existing things this version assumes

The playbooks target the configured accounts and installation paths. They are not yet a
general fresh-server infrastructure installer. They assume:

- SSH access, NUS network access to NQCH, and write permission for the two roots;
- server Python 3.12, NQCH Slurm access and the existing vendor/platform seed paths;
- AWS Git, screen, uv, `pdflatex`, fonts and the existing TeX packages;
- reachable existing API with calibration/results and an appropriate best-run
  reference, plus valid API/Slack/GitHub credentials;
- the existing GitHub repository/Pages configuration.

The database server, RDS, hardware drivers' compatibility, physical electronics, VPN/SSH
accounts and Pages service are not provisioned by these playbooks.

## First preparation versus an update

The initial preparation command is:

```sh
ansible-playbook playbooks/deploy.yml
```

On a fresh target root it leaves scheduling inactive. On an active NQCH installation,
the deployment preflight refuses to proceed. Stop automation separately before deployment. For an
existing installation, follow the [maintenance procedure](RUNBOOK.md#6-apply-a-change)
to stop scheduling, wait for NQCH jobs and the AWS reporting loop to finish, deploy,
then restart.

Syntax/task review can be done locally:

```sh
ansible-inventory --graph
ansible-playbook playbooks/deploy.yml --syntax-check
ansible-playbook playbooks/deploy.yml --list-tasks
```

A fresh-install `--check` is not a full installation simulation because later steps need
files/environments produced by earlier ones. The controller baseline is Ansible core
2.21.6. Use a reviewed deployment commit as the baseline for version rollback; installed
package versions are recorded in the deployment manifest.

## NQCH activation and generated files

The experiment runtime configuration includes `enabled`, initially false on a fresh
deployment. The start/stop playbooks update this boolean and the two cron entries. The
deployment preflight refuses changes while enabled is true or Slurm jobs are
queued/running. No NQCH state/ directory is created.

The launcher directs Matplotlib font information to tmp/matplotlib and other application
caches under tmp/. NQCH pip download caching is disabled. The inventory also directs
possible Ansible asynchronous-task files under tmp/ansible-async. AWS retains its
existing state/cache folders, activation flag and reporting setup.

## Server-specific helper installation

The common role installs only the shared runtime.py, manifest.py and launcher. The
experiments role installs verify_workspace.py and run.sbatch on NQCH. The reporting role
installs prepare_reporting.py and its Git authentication helper on AWS. Each role removes known helpers belonging only to the other server and
superseded helper names, so upgrades do not accumulate unused scripts. The shared
runtime program itself still contains both sets of actions; this change separates
installed helper files, not its internal code.

NQCH's credentials.env uses the original application's unquoted KEY=value format,
without export prefixes. Ansible checks values are safe for both those existing readers
and the shell launcher before writing the private file; failed checks do not log secret
values. AWS retains its existing quoted/export format.
