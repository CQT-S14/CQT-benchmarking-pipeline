"""Runtime entry points for the new deployment only. No action runs on import."""
import argparse
import contextlib
import datetime
import fcntl
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
import urllib.request

def command(argv, cwd=None, capture=False, env=None):
    return subprocess.run(argv, cwd=cwd, env=env, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None)

def say(message):
    print(f"[{datetime.datetime.now().isoformat(timespec='seconds')}] {message}", flush=True)

@contextlib.contextmanager
def lock(path):
    with path.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield

def poll(root):
    app = root / "apps/CQT-reporting"
    parts = command([sys.executable, str(app / "poll.py")], cwd=app, capture=True).stdout.split()
    if len(parts) != 2 or any(not x.isalnum() for x in parts):
        raise RuntimeError("Database poll did not return a valid calibration/run pair")
    return parts

def publish(root, cfg, report, pair):
    repo = root / "publishing"
    branch = cfg["publishing_branch"]
    env = {**os.environ, "GIT_ASKPASS": str(root / "deployment_scripts/git-askpass"),
           "GIT_TERMINAL_PROMPT": "0"}
    for attempt in range(cfg["publish_attempts"]):
        command(["git", "fetch", "--depth=1", "origin", branch], cwd=repo, env=env)
        # Dedicated disposable publishing tree: no user code or report generation here.
        command(["git", "reset", "--hard", "FETCH_HEAD"], cwd=repo)
        shutil.copy2(report, repo / "report.pdf")
        command(["git", "add", "--", "report.pdf"], cwd=repo)
        status = command(["git", "diff", "--cached", "--name-only"], cwd=repo, capture=True).stdout
        if not status:
            say("Remote report already matches; no publishing commit needed")
            return
        command(["git", "-c", "user.name=" + cfg["git_name"], "-c",
                 "user.email=" + cfg["git_email"], "commit", "-m",
                 f"Ansible pipeline report run_id={pair[1]}"], cwd=repo)
        try:
            command(["git", "push", "origin", "HEAD:refs/heads/" + branch], cwd=repo, env=env)
            return
        except subprocess.CalledProcessError:
            if attempt + 1 == cfg["publish_attempts"]:
                raise
            time.sleep(2)
    raise RuntimeError("Publishing did not complete")

def report_once(root, cfg, force=False):
    app = root / "apps/CQT-reporting"
    pair = poll(root)
    marker = root / "state/last-seen.json"
    if not force and marker.exists() and json.loads(marker.read_text()) == pair:
        say("No new results: " + pair[1])
        return
    command(["bash", str(app / "report.sh"), "specific-best-pdf", *pair], cwd=app)
    pdf = app / "report.pdf"
    if not pdf.is_file() or pdf.stat().st_size == 0:
        raise RuntimeError("No PDF was produced")
    if cfg["publish_enabled"]:
        publish(root, cfg, pdf, pair)
    marker.write_text(json.dumps(pair) + "\n")
    say(("Published" if cfg["publish_enabled"] else "Generated") + " report for run " + pair[1])

def health(root, cfg):
    logdir = root / "logs"
    outs = sorted(logdir.glob("slurm_sinq20_dev_*.out"), key=lambda p: p.stat().st_mtime)
    errs = sorted(logdir.glob("slurm_sinq20_dev_*.err"), key=lambda p: p.stat().st_mtime)
    today = datetime.date.today()
    issues = []
    if not outs or datetime.datetime.fromtimestamp(outs[-1].stat().st_mtime).date() != today:
        issues.append("The Ansible benchmarking job produced no Slurm output today.")
    if errs and errs[-1].stat().st_size > 10:
        issues.append("The latest Ansible benchmarking Slurm error log is non-empty: " + errs[-1].name)
    text = (":warning: *Ansible benchmarking pipeline — technical checks failed*\n" +
            "\n".join(issues)) if issues else cfg["slack_message"]
    text += "\n\n_Run at " + datetime.datetime.now().strftime("%Y-%m-%d %H:%M") + " — Ansible deployment_"
    request = urllib.request.Request(os.environ["SLACK_NOTIFICATIONS_WEBHOOK"],
              data=json.dumps({"text": text}).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        if response.read().decode().strip() != "ok":
            raise RuntimeError("Slack did not acknowledge notification")
    say("Slack health notification sent")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=pathlib.Path, required=True)
    parser.add_argument("action", choices=["submit", "execute", "health", "report-once", "report-loop"])
    parser.add_argument("--trial", action="store_true", help="Explicit manual trial while automation is inactive")
    args = parser.parse_args()
    cfg = json.loads(args.config.read_text())
    root = pathlib.Path(cfg["root"]).resolve()
    # NQCH activation lives in runtime configuration. AWS retains its existing
    # polling-loop flag; the two hosts are maintained independently.
    enabled = (cfg.get("enabled") is True if args.action in {"submit", "execute", "health"}
               else (root / "state/enabled").exists())
    if not enabled and not args.trial:
        raise RuntimeError("Deployment inactive; use the reviewed start playbook or an explicit --trial")
    if args.action == "submit":
        argv = [cfg["sbatch"], str(root / "deployment_scripts/run.sbatch")]
        if args.trial:
            argv.insert(1, "--export=ALL,CQT_PIPELINE_TRIAL=1")
        command(argv, cwd=pathlib.Path(cfg.get("experiments_app", str(root / "apps/CQT-experiments"))))
    elif args.action == "execute":
        # Match the original Slurm entry point: preserve the runner's stdout,
        # stderr, signals and exit status, without adding a wrapper traceback.
        os.chdir(pathlib.Path(cfg.get("experiments_app", str(root / "apps/CQT-experiments"))))
        os.execv(sys.executable, [sys.executable, "-u", "scripts/scripts_executor.py", "--device", cfg["device"]])
    elif args.action == "health":
        health(root, cfg)
    elif args.action == "report-once":
        with lock(root / "state/reporting.lock"):
            report_once(root, cfg, force=args.trial)
    else:
        with lock(root / "state/reporting.lock"):
            while (root / "state/enabled").exists():
                try:
                    report_once(root, cfg)
                except Exception as exc:
                    # Never print exceptions that can contain credential-bearing URLs.
                    say("Reporting cycle failed: " + type(exc).__name__ + "; see preceding command diagnostics")
                time.sleep(cfg["poll_interval"])

if __name__ == "__main__":
    main()
