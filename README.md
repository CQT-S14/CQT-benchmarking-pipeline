# CQT benchmarking pipeline

Deploy and operate the lab's benchmarking pipeline with Ansible.
`CQT-experiments` runs on NQCH and uploads calibration and result archives to the
existing database. `CQT-reporting` on AWS compares a recent run with a reference
run and publishes a PDF on [GitHub Pages](https://cqt-s14.github.io/CQT-reporting/).

```mermaid
flowchart LR
    N["NQCH: cron → Slurm → CQT-experiments"] -->|uploads| D[("Database API")]
    D -->|downloads| A["AWS: CQT-reporting"]
    A --> P["PDF on GitHub Pages"]
    N -->|execution logs| H["NQCH: scheduled health check"]
    H --> S["Slack"]
```

Ansible runs from your Mac over SSH. It installs code, Python environments,
configuration and automation inside `~/benchmarking-pipeline/` on each server.
After deployment, the servers run independently of your laptop. Servers, network
access, the database service and GitHub Pages must already exist.

**Hardware status:** experiment execution requires Keysight control electronics,
which are currently unavailable. Uploads and PDF generation can complete after
experiment failures; their success does not establish scientifically valid results.

## Configuration and source code

| Location | Purpose |
| --- | --- |
| [config/pipeline.yml](config/pipeline.yml) | Repository branches/versions, schedules, Slack text and service settings |
| [inventory/hosts.yml](inventory/hosts.yml) | SSH aliases, users and installation paths for the two servers |
| [playbooks/](playbooks/) | Deploy, start, stop and explicitly requested trial operations |
| [roles/](roles/) | Shared setup and separate NQCH/AWS installation tasks |
| [files/](files/) | Launcher support and orchestration scripts installed under `deployment_scripts/` |

Experiment code remains in [CQT-experiments](https://github.com/CQT-S14/CQT-experiments),
with [CQT-qibocal](https://github.com/CQT-S14/CQT-qibocal) and
[CQT-qibolab](https://github.com/CQT-S14/CQT-qibolab) installed together as editable
packages using the experiments repository's workspace recipe to generate the virtual environment with pinned versions and correct reproducible dependencies. All three CQT repos are by default checked out to branch `develop`. A manual branch switch on NQCH affects subsequent runs; an Ansible
deployment checks out the configured branches again. Dependency changes may require
updating the environment. See [branch control](docs/PIPELINE.md#which-branches-are-used-and-who-controls-them).

Report code and templates remain in [CQT-reporting](https://github.com/CQT-S14/CQT-reporting).
This repository selects its deployed version and controls when it runs and publishes.

## Deploy

Use Ansible on your local machine (eg. laptop),
with SSH access to both servers (NQCH and AWS) and NUS network access. Review [setup requirements](docs/SETUP.md#existing-things-this-version-assumes)
for the server software, Keysight environment and calibration files expected by
this deployment.

Create `../cqt-benchmarking-pipeline_SECRETS.yml` outside this repository using the
[placeholder example](examples/secrets.example.yml). Supply the API token, Slack
webhook and GitHub publishing token, restrict the file to mode `0600`, and keep it
out of Git. SSH authentication uses your existing local machine keys.

For an initial installation, run from this repository's root:

```bash
export CQT_PIPELINE_SECRETS="$(cd .. && pwd)/cqt-benchmarking-pipeline_SECRETS.yml"
ansible-playbook playbooks/deploy.yml --syntax-check
ansible-playbook playbooks/deploy.yml
```

`deploy.yml` installs the application code, environments and configuration without activating scheduled execution. After deployment, activate the pipeline:

```bash
ansible-playbook playbooks/start.yml -e confirm_activation=true
```
This installs the NQCH experiment-submission and Slack health-check schedules and starts the AWS reporting process.

For an **existing running installation**, follow the
[maintenance procedure](docs/RUNBOOK.md#6-apply-a-change): stop the relevant
new automation, let running work finish, deploy, then restart.

## Scheduled operation

| Action | Default schedule |
| --- | --- |
| NQCH submits the experiment job to Slurm | Daily at **19:37**, Singapore time |
| NQCH checks experiment logs and sends Slack status | Daily at **22:05**, Singapore time |
| AWS checks for new data and generates/publishes a report | Polls every **60 seconds** |

Slack is a separate scheduled log check, **not a report-publication notification**.
The AWS reporting loop runs in a `screen` session; after a server reboot it needs
to be started again using the start playbook.

Startup and publication use this deployment's own configuration and credentials.
Only one installation should publish to the configured `gh-pages` branch.

## Documentation

| Guide | Contents |
| --- | --- |
| [Pipeline](docs/PIPELINE.md) | Execution, editable branches, data flow, reports and notifications |
| [Setup](docs/SETUP.md) | Prerequisites, credentials and how Ansible builds each installation |
| [Server guide](docs/SERVER_GUIDE.md) | Installed folders, scripts, environments and output locations |
| [Runbook](docs/RUNBOOK.md) | Status checks, updates, start/stop, troubleshooting and recovery |
