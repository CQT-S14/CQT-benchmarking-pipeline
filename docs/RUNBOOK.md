# Operating the benchmarking pipeline

For an explanation before commands, read [how the pipeline works](PIPELINE.md). See the
[server guide](SERVER_GUIDE.md) for installed paths and file responsibilities. This page
is the command reference for an operator who already knows which component they want to
inspect or change.

## 1. Where to run commands

Run Ansible **on the deployment controller**, from the repository root with the NUS VPN
connected:

```sh
cd /path/to/CQT-benchmarking-pipeline
export CQT_PIPELINE_SECRETS="$(cd .. && pwd)/cqt-benchmarking-pipeline_SECRETS.yml"
```

Set CQT_PIPELINE_SECRETS in the current shell before invoking Ansible. Credentials remain outside the Git repository. The SSH
aliases select the existing user/key; no manual environment activation is needed before
running Ansible or a scheduled pipeline job.

| Target | SSH alias | Installation root |
| --- | --- | --- |
| NQCH experiments/health | `cqt-paul-server-nqch-deploy` | `/mnt/home/nqch-deploy/benchmarking-pipeline` |
| AWS reporter/publisher | `cqt-ale-server-benchmarking` | `/home/benchmarking/benchmarking-pipeline` |

The legacy NQCH submission and Slack-check cron entries are commented out, and its
AWS polling/reporting process is stopped. The Ansible-managed installation operates
independently; start/stop playbooks do not restart legacy automation.

## 2. Inspect status without causing work

These commands only inspect state/logs:

```sh
ssh cqt-paul-server-nqch-deploy 'crontab -l'
ssh cqt-paul-server-nqch-deploy 'squeue -u nqch-deploy'
ssh cqt-ale-server-benchmarking 'screen -ls'
ssh cqt-ale-server-benchmarking 'tail -30 ~/benchmarking-pipeline/logs/reporting.log'
ssh cqt-ale-server-benchmarking 'cat ~/benchmarking-pipeline/state/last-seen.json'
```

What to expect:

| Observation | Interpretation |
| --- | --- |
| Ansible-managed cron blocks `cqt-benchmarking-ansible experiments` and `health` | Ansible-managed schedules are installed: 19:37 and 22:05 SGT |
| Screen named `cqt-benchmarking-ansible` | The Ansible-managed watcher session exists; numeric IDs can change |
| Screen named `benchmarking` | A separate legacy watcher is running; it is not managed by these playbooks |
| Recent `No new results` lines | Ansible-managed watcher is polling and finding the already-processed pair |
| `Published report for run ...` | Ansible-managed watcher completed its Git publication path for that run |
| `Reporting cycle failed` | Inspect preceding command diagnostics and the relevant application log |
| `last-seen.json` | Last calibration/run pair handled successfully; it is not a running-process indicator |

NQCH uses the boolean `enabled` in `config/runtime.json`; start/stop update it. AWS
retains its separate `state/enabled` flag. An enabled setting or flag alone does not
prove cron or a process is working. NQCH has no state/ or cache/ folder; its generated
cache files live under tmp/.

**`trial_action=health` is not a read-only status check: it sends a Slack message.**
Routine inspection uses the commands above and does not add notifications.

## 3. Follow a run when something looks wrong

### Submission / experiments: NQCH

Start with `squeue`. For a known job ID, use `sacct -j JOBID
--format=JobID,State,ExitCode,Elapsed` on NQCH, replacing `JOBID` with the number. A job
missing from `squeue` may simply have finished; check accounting and logs for its final
state.

For a queued/running job, `scontrol show job JOBID` shows its command. The Ansible-managed entry
point is `~/benchmarking-pipeline/deployment_scripts/run.sbatch`; the original nightly
entry point is its existing `run_sinq20_dev.sh`. Other projects also use this user.

| File under the NQCH installation root | What to look for |
| --- | --- |
| `logs/submission.log` | Slurm submission result; appears when scheduled submission first runs |
| `logs/slurm_sinq20_dev_JOBID.out` | Experiment progress, child errors and upload responses |
| `logs/slurm_sinq20_dev_JOBID.err` | Batch stderr; can be empty even when the application records failures in stdout |
| `CQT-experiments/logs/runscripts.log` | Application-level execution details |
| `logs/health.log` | Whether the scheduled Slack check ran; appears after that cron action |

Look for the calibration and results upload responses to distinguish an experiment
failure from an upload failure. Do not infer success from an empty stderr file alone.
The [trial record](history/TRIAL_RESULTS.md) shows the existing Keysight connection and
missing-module errors that were reproduced.

### Data / PDF / publication: AWS

| Question | Where to inspect under the AWS installation root |
| --- | --- |
| Did the watcher discover/process a run? | `logs/reporting.log`, `state/last-seen.json` |
| Were its data downloaded? | `apps/CQT-reporting/data/` |
| Did Python render the report? | `apps/CQT-reporting/report.tex`, `build/`, application diagnostics in the screen log |
| Did LaTeX compile? | `apps/CQT-reporting/logs/pdflatex.log`, `report.pdf` |
| Did Git commit/push? | `logs/reporting.log`, `publishing/` Git history |
| Is Pages serving it? | [Report site](https://cqt-s14.github.io/CQT-reporting/) and the repository's Pages deployment status |

A push is not the same as a completed Pages build. A PDF is not proof of valid physical
experiments. The independent 22:05 Slack check verifies neither of these AWS stages; see
[the notification behavior](PIPELINE.md#8-the-separate-slack-path).

The private files `config/credentials.env` and NQCH’s `config/qibo-client.json` contain
credentials. They are not log files to paste into Git or diagnostic messages.
`deployment-manifest.json` records non-secret installed-version/configuration hash
information for comparing the installation with its intended settings.

## 4. Identify the change type

| Change | Edit / procedure |
| --- | --- |
| Slack wording | `slack_status_message` in `config/pipeline.yml`; NQCH-only procedure below |
| Submission/health time | Hour/minute fields in `config/pipeline.yml`; restart applies cron settings |
| Experiment or report algorithms/content | Change their application repository first, then select its branch (NQCH) or commit (AWS reporting) |
| Deployed application version | `experiment_sources[*].branch` for NQCH; `reporting_revision` for AWS |
| NQCH package compatibility | `CQT-experiments/workspace/compatibility_matrix.toml` and its setup recipe; actual installed versions are recorded in the manifest |
| AWS package versions | `requirements/reporting-constraints.txt`, reviewed with the reporting version |
| New orchestration behavior | Currently `files/runtime.py` and launcher templates; test/review before deployment |
| Secret values | Private sibling YAML, then deploy to the affected host(s) |
| Calibration snapshot | Requires an explicit reviewed refresh procedure; ordinary deploy does not refresh it |
| Retiring a legacy installation | Stop its automation separately and retain any vendor/calibration seed resources required by deployment |

Update experiment source branch names in place, retaining the current list names and
order. See [branch control](PIPELINE.md#which-branches-are-used-and-who-controls-them)
for defaults and manual checkout behavior. `reporting_revision` selects reporting code. Keep `deployment_name` and `screen_name` stable unless a migration of their
managed cron and session identities is part of the maintenance plan.

## 5. Prepare for maintenance

Work outside the daily submission time. Let pending/running jobs from the
Ansible-managed installation finish before changing its code, environment or platform
files.

`stop.yml` does not cancel Slurm jobs. An already executing runner continues; a pending
NQCH job starting after enabled becomes false will be refused by the inactive entry
point. Draining the Ansible-managed jobs first avoids that case. The legacy pipeline and
other projects' jobs are not targets of this procedure.

Preserve local edits before applying changes. Use reviewed source and configuration
commits as the baseline for deployment and version rollback.

## 6. Apply a change

### Slack wording only

Edit the YAML text, then after the Ansible-managed NQCH jobs finish:

```sh
ansible-playbook playbooks/deploy.yml --syntax-check
ansible-playbook playbooks/stop.yml --limit nqch
ansible-playbook playbooks/deploy.yml --limit nqch
ansible-playbook playbooks/start.yml --limit nqch -e confirm_activation=true
```

This leaves the AWS watcher running. The next scheduled health check uses the new text;
these commands do not send a test message. The notification remains one daily scheduled
check, independently of how many runs or polls occurred.

### Application, environment or general changes

After the Ansible-managed jobs finish, stop the Ansible-managed automation:

```sh
ansible-playbook playbooks/stop.yml
```

Check `screen -ls` on AWS and wait for **`cqt-benchmarking-ansible` to disappear**. The
loop lets an in-progress report finish, then exits after its current cycle/sleep. That
can take a polling interval plus report-processing time. The original screen remains
separate.

After editing/reviewing the selected source/configuration, validate and apply:

```sh
ansible-playbook playbooks/deploy.yml --syntax-check
ansible-playbook playbooks/deploy.yml --list-tasks
python3 -m unittest discover -s tests -v
ansible-playbook playbooks/deploy.yml
ansible-playbook playbooks/start.yml -e confirm_activation=true
```

Tests need Python 3.12 or newer. `deploy.yml` prepares files; it neither stops active
processes nor disables them. Do not use it as a substitute for the stop/wait
sequence. Inspect manifests, schedules and the resumed log.

Restart resumes latest-run polling from its existing marker. It does not queue all
intermediate results missed during downtime.

## 7. Stop, restart or recover after reboot

| Intention | Controller command |
| --- | --- |
| Stop only Ansible-managed automation | `ansible-playbook playbooks/stop.yml` |
| Start the prepared Ansible-managed installation | `ansible-playbook playbooks/start.yml -e confirm_activation=true` |

Stopping removes the Ansible-managed cron blocks, sets NQCH enabled=false and removes
the AWS enable flag. It does not delete applications, environments, data, PDFs, logs or
processed-run markers, cancel Slurm jobs, or manage legacy publishing. Use the
maintenance/drain guidance above and wait for the Ansible-managed screen to exit.

Starting is safe to repeat; live verification produced zero changes and no additional
screen/cron entries. It does not immediately submit an experiment: submission waits for
its scheduled time. The watcher starts polling immediately and may publish if the shared
database has a different latest run.

**Screen does not survive an AWS reboot.** There is no new boot service or `@reboot`
entry. Use `start.yml` after reboot and verify the actual session/log; persistent enable
files do not recreate a process. The original screen is not started or managed by that
playbook.

## 8. Perform an intended one-off operation

These commands cause real work, not status inspection. Stop/drain the new automation and
wait for its watcher to exit before an isolated manual trial. The watcher holds the same
report lock even while sleeping, so a concurrent manual report is not the way to test an
active watcher.

Select one operation:

```sh
# Submit one real Slurm job.
ansible-playbook playbooks/trial.yml -e trial_action=submit -e confirm_trial=true
```

Wait for that job to finish and inspect its upload/exit status. Then, if intended:

```sh
# Regenerate and publish the latest database run, even if previously seen.
ansible-playbook playbooks/trial.yml -e trial_action=report-once -e confirm_trial=true
# Read the new NQCH logs and send one real Slack notification.
ansible-playbook playbooks/trial.yml -e trial_action=health -e confirm_trial=true
```

Keep any other publisher for the same output branch stopped. Restart the Ansible-managed automation when the
manual work is complete. Normal inspections do not call these trial actions.

## 9. Publication troubleshooting

Check publish_enabled in config/pipeline.yml, the GitHub token's repository access,
and the configured reporting_repository/publishing_branch. Inspect logs/reporting.log
for the failed command and verify the generated PDF exists and is non-empty.

The reporter fetches the output branch and retries rejected pushes a bounded number
of times. It never force-pushes. A failed publication leaves state/last-seen.json
unchanged, allowing a later cycle to retry. Use the explicit report trial in section 8
only when regeneration and publication are intended.

Startup and publication do not require legacy files or a publishing-handover receipt.
Do not run a second publisher against the same output branch.

## 10. Roll back an application/deployment version

Preserve current edits, wait for pending and running jobs to finish, stop the
Ansible-managed automation and wait for its AWS screen to exit. Select a reviewed source
and configuration commit as the rollback target.

Once there is a known-good commit, inspect it and replace `KNOWN_GOOD_COMMIT` below with
its actual hash. With current work safely saved:

```sh
git restore --source=KNOWN_GOOD_COMMIT -- config inventory roles files requirements playbooks ansible.cfg
git diff
ansible-playbook playbooks/deploy.yml --syntax-check
ansible-playbook playbooks/deploy.yml
ansible-playbook playbooks/start.yml -e confirm_activation=true
```

Review restored targets, code and constraints together before deploying. Inspect new
manifests and actual status afterward. Reapplying older requirements does not prune
every extra package a later version installed: this is source/settings and
declared-dependency rollback, not an environment-image restore. Database rows, published
history, generated reports and state markers are not rolled back.

An exact environment rebuild needs a reviewed procedure. Do not improvise one by
deleting parts of an active environment or source tree.

## 11. Calibration and permanent decommissioning

`platforms/` is copied once. A redeploy does not refresh it, and changing only
`platform_revision` does not replace the existing snapshot. Review a refresh of the
deployment copy and its revision before a future hardware-validation run.

Deployment still checks the vendor-environment and calibration seed paths listed
in [SETUP.md](SETUP.md), even when their deployment copies already exist. Runtime
execution uses the copies under benchmarking-pipeline. Removing those seed resources
can break a later deployment and must be handled separately.

Startup and publication no longer depend on legacy wrappers, receipts or checksums.
The legacy installation can remain stopped or be decommissioned without preserving
those files for this reporter. These playbooks do not delete or restart it.
