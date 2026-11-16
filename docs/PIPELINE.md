# How the pipeline works

`CQT-experiments` executes experiment scripts on NQCH and uploads their outputs to the
database API. `CQT-reporting` on AWS downloads a recent run and a reference run,
generates a PDF and publishes it through GitHub Pages. A separate scheduled NQCH check
reads execution logs and sends a Slack status message.

This guide follows those execution paths and explains branch selection, environment
behavior and the boundary between deployment and runtime operations.

## 1. The components and what each needs

| Component | What it does | What it needs |
| --- | --- | --- |
| NQCH cron | Starts submission and the independent health check at their configured times | The user's installed cron entries and executable launcher |
| Slurm | Queues and executes the submitted batch job | Access to partition `sinq20`, the batch script and readable home-directory files |
| `CQT-experiments` | Selects experiments, runs their scripts, collects artifacts and uploads them | Its experiment list, Python libraries, calibration/platform files and API credentials |
| Qibo | Supplies circuits, gates and backend interfaces used by the experiment scripts | Installed Python package; version is pinned by workspace enviroment generation through the compatibility matrix. |
| Qibocal | Supplies calibration/characterisation routines used by some experiments | Its editable checkout, Qibolab and numerical dependencies |
| Qibolab | Connects the software experiment to a configured hardware platform | Its editable checkout, platform configuration and appropriate vendor SDK |
| Keysight QCS SDK | Provides the vendor-specific interface expected by this deployment | Installed SDK, compatible configuration and a reachable Keysight control system |
| Existing database API | Stores and retrieves calibration/results; records the chosen best/reference run | The existing external service and an API token |
| AWS watcher | Detects a new run and coordinates report generation/publication | A persistent process, API access and its processed-run marker |
| `CQT-reporting` | Downloads the selected run/reference, makes plots and renders LaTeX | API data, a selected best-run reference, its Python dependencies and templates |
| `pdflatex` | Compiles the rendered LaTeX into a PDF | Existing TeX installation, fonts/packages and generated figures |
| Git / GitHub Pages | Commits the new PDF and serves it publicly | A publishing checkout, GitHub write credentials and Pages configured for `gh-pages` |
| NQCH health check / Slack | Reads experiment logs and posts the daily status | Local Slurm logs and the existing Slack webhook |


## 2. Start of a run: NQCH

At **19:37 Singapore time**, the Ansible-managed cron entry calls:

```text
~/benchmarking-pipeline/deployment_scripts/run submit
  -> runtime.py: submit
  -> sbatch ~/benchmarking-pipeline/deployment_scripts/run.sbatch
  -> Slurm queues the job and assigns a job ID
```

Submission returning a job ID means Slurm accepted the job. It does not mean the
experiments have finished or succeeded. There can be a delay before execution if other
things are running or queued in front.

When Slurm starts the allocation:

```text
run.sbatch
  -> deployment_scripts/run execute
  -> CQT-experiments/scripts/scripts_executor.py --device sinq20
```

`deployment_scripts/run` loads the installation's credentials, Python path and private
cache/configuration paths. The batch script selects the Slurm partition, working
directory and log destinations. The Python runner then uses the application code.

### What the experiment runner does

The runner reads `CQT-experiments/pipeline/experiment_list.ini`. Its `[calibration]`,
`[1]`, `[2]`, `[3]` groups determine the enabled experiment scripts. It runs the initial
group, derives available qubits/edges from the calibration/results, and runs applicable
single- and multi-qubit experiments. Changing that experiment list is an
application-source change, not the same as changing the daily cron schedule.

The runner imports Qibo and uses Qibocal/Qibolab where those experiments need them.
Qibolab reads the copied platform configuration in `platforms/` and tries the configured
vendor interface. The deployment is the existing Keysight route.

### Which Python files it actually imports

| Library | Location in the NQCH installation |
| --- | --- |
| Qibo and most numerical/ML libraries | `envs/runtime/lib/python3.12/site-packages/` |
| Qibocal | `CQT-qibocal/src/qibocal/` |
| Qibolab | `CQT-qibolab/src/qibolab/` |
| Keysight QCS and vendor fallback packages | `envs/keysight/lib/python3.12/site-packages/` |

All three NQCH repositories are installed together in *editable* mode. CQT-experiments
executes directly from its checkout; Python imports Qibocal and Qibolab from the
checkout paths listed above. Most other dependencies are installed in envs/runtime.
Keysight packages are available from the separate fallback environment after the primary
environment.

### Which branches are used, and who controls them?

The configured deployment branches are:

| Repository inside ~/benchmarking-pipeline/ | Branch checked out by Ansible |
| --- | --- |
| CQT-experiments | develop |
| CQT-qibocal | develop |
| CQT-qibolab | develop |

All three repositories default to `develop`. The selected branches are defined by
`experiment_sources[*].branch` in `config/pipeline.yml`. These are named branch
checkouts, not detached commit checkouts.

**Between deployments, an operator can manually switch any of these checkouts to another
branch on NQCH. The next scheduled run uses the files checked out there when its Python
programs start.** Cron runs the launcher, not Ansible. Neither the launcher nor Slurm
fetches, pulls, checks out, resets or enforces a Git revision. Change branches only
between runs, since running programs may already have imported code.

Editable installation does not install new dependencies when a branch changes. If a
branch changes dependency requirements or package layout, the environment installation
must be updated as appropriate. A CQT-experiments branch must retain the optional
credentials/platform-path settings to use this installation's isolated configuration
rather than the original server paths.

An explicitly run Ansible deployment checks out the configured branches again and
fast-forwards them from origin. It refuses conflicting edits or divergent history; it
does not force-reset them. The environment completion marker no longer pins Git
revisions or requires a rebuild merely because a code commit/branch changes. It only
records that workspace installation completed. Compatibility and editable locations are
still checked during deployment. Installed versions and actual commits are recorded in
deployment-manifest.json.

## 3. What identifies the output

There are two important identifiers in addition to the Slurm job number:

| Identifier | Example | Meaning |
| --- | --- | --- |
| Slurm job ID | `67629` | The scheduler's record of one submitted job |
| Run ID | `20261115210627` | The application's timestamp-shaped label grouping one run's experiment artifacts |
| Calibration hash | `b2299eaa7ae1be1cfe1f1d7bfff494abbd2da119` | The Git commit used to identify the platform/calibration repository snapshot |

`CQT-experiments` running on NQCH writes files inside its own checkout:

```text
CQT-experiments/
├── current_run_id.json                  exists while the runner is using it
├── data/
│   ├── calibrations/<calibration-hash>/  copied platform/calibration files
│   └── <calibration-hash>/<run-id>/      experiment outputs, grouped by experiment
└── logs/runscripts.log                  application-level progress and errors
```

`current_run_id.json` is normally removed at the end. The calibration Git hash labels a
repository revision; it is not proof that every working file was clean or that the
calibration is suitable for today's hardware. The deployment manifest also records
hashes of the copied platform files.

## 4. Upload: how the two servers communicate

At the end of the runner, the bundled API client configures `CQT_SERVER_URL` and
`CQT_API_TOKEN`, uploads the calibration snapshot and then the result archive. Existing
calibration entries can return `presaved`; new results are associated with their
calibration hash and run ID.

The configured endpoint is `http://54.169.91.191`. Lab infrastructure documentation
describes that existing service as a Flask API on a separate AWS EC2 instance, backed by
PostgreSQL on RDS. These Ansible playbooks do not create or administer that
infrastructure. Neither pipeline client needs the RDS administrator password; both use
the API token.

NQCH and the AWS reporting server do not copy files directly to each other by SSH. NQCH
uploads to the API; the reporter downloads from it. The database is therefore the
handoff between CQT-experiments on NQCH and CQT-reporting on AWS.

**An upload can happen after an experiment fails.** The runner records failed experiment
exit codes and can still reach its upload section after failures. It can upload partial
artifacts and finally exit nonzero. A database row is evidence of upload, not evidence
that all experiments succeeded.

## 5. Detecting a run: AWS

The Ansible-managed screen session keeps this process alive after SSH disconnects:

```text
deployment_scripts/run report-loop
  -> runtime.py checks the API through apps/CQT-reporting/poll.py
  -> compare the returned hash/run pair with state/last-seen.json
```

`poll.py` asks for the latest calibration metadata, then the most recent result with a
run ID under that calibration. It does not download all experiment files on every poll.
If the returned pair matches the saved pair, the loop logs `No new results` and sleeps.

After a cycle the process sleeps for **60 seconds**. Report generation adds its own
processing time; this is a loop with a sleep, not an exact wall-clock cron tick. Polling
does not send Slack notifications.

This is latest-run processing. It is not a queue that guarantees backfilling every run
uploaded while the reporter was stopped. The original and Ansible-managed NQCH
installations of CQT-experiments share the API, so CQT-reporting can discover uploads
from either installation.

## 6. Making the PDF

For a different hash/run pair, the runtime wrapper calls the root-level application
script with those exact identifiers:

```text
apps/CQT-reporting/report.sh specific-best-pdf CALIBRATION_HASH RUN_ID
```

The application then:

1. Uses `download.py` and `clientdb/client.py` to download that run and its
   calibration into the AWS application's `data/` directory.
2. Requests the database's selected **best/reference run**, which can have a
   different calibration hash, and downloads it too. This reference must already
   be defined in the existing service; Ansible does not choose it.
3. Runs `src/main.py`, with plotting/context helpers and Jinja templates, to
   produce figures and `report.tex`.
4. Runs `pdflatex` to create `build/report.pdf`, then copies it to `report.pdf`
   and `reports/`.

The `.venv` entry inside this application is a link to the new `envs/runtime`
environment because its original `report.sh` expects that name. The application uses the
same reporting environment through that link.

The plotting/report code and its templates remain in `CQT-reporting`; Ansible does not
generate the scientific report itself. A PDF can include incomplete or unavailable
measurements, so compilation success is a separate question from scientific validity.

## 7. Publishing the PDF

The orchestration helper copies the generated PDF into the separate `publishing/`
checkout of the `gh-pages` branch. It fetches current remote history, commits the
changed `report.pdf`, and makes a normal push. It never force-pushes; the bounded retry
handles a rejected push. Other files already on that branch, such as `index.html`,
remain present.

GitHub Pages then builds/serves that branch at [the report
site](https://cqt-s14.github.io/CQT-reporting/). A successful Git push and a completed
Pages deployment are distinct events. The automatic wrapper records push success; served
content can be verified separately by comparing the PDF hash.

`state/last-seen.json` advances after the wrapper successfully handles the run and, with
publication enabled, completes publishing. An error before then leaves the marker
unchanged so the next cycle can try again. `state/reporting.lock` prevents another
instance of the reporting process from running concurrently.

Publication uses the configured GitHub credentials and this installation's publishing
checkout. It does not read another installation's scripts, receipts or checksums.
Only one installation should publish to the same output branch at a time.

## 8. The separate Slack path

At **22:05** the Ansible-managed NQCH cron entry calls `deployment_scripts/run health`.
That command checks:

- whether its newest Slurm `.out` file is dated today;
- whether its newest Slurm `.err` file is larger than 10 bytes.

It posts either the configured warning/status wording or a check-failure message to
Slack. It does not query the database, inspect the AWS report, wait for Pages, or check
Slurm's exit status. Child experiment errors can be recorded in stdout while stderr is
empty. An empty stderr file therefore does not establish experiment success.

The health check runs independently of report publication and database polling. There is
no automatic notification after each publication or polling cycle. A manual
`trial_action=health` invocation sends an additional message regardless of the daily
notification schedule.

The scheduled health check reads only this installation's NQCH log directory.

## 9. Where Ansible fits

Ansible is the installation and control tool on the deployment controller. It connects
by SSH when an operator deploys, starts or stops the prepared installation. It supplies
code versions, environments, paths, settings, credentials and the scheduling entries.
After that, cron, Slurm, Python and screen operate on the servers themselves.

The deployment repository also provides `files/runtime.py` and the launchers used for
submission, experiment execution, log checks, polling and publication. Application
algorithms and report templates remain in their respective repositories. The [setup
explanation](SETUP.md) maps each local file to what it creates, and the [server
guide](SERVER_GUIDE.md) shows which resulting files execute daily.
