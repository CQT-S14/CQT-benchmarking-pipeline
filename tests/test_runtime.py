"""Offline checks: fake credentials and local Git only, no SSH/hardware/Slack."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

FILES = Path(__file__).resolve().parents[1] / "files"

def load(name):
    spec = importlib.util.spec_from_file_location(name, FILES / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

runtime = load("runtime")

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        for folder in ["state", "config", "logs", "apps/CQT-reporting", "deployment_scripts"]:
            (self.root / folder).mkdir(parents=True)
        self.cfg = {"root": str(self.root), "sbatch": "/fake/sbatch", "device": "sinq20",
                    "publishing_branch": "gh-pages", "publish_attempts": 2,
                    "git_name": "Offline Test", "git_email": "test@example.invalid",
                    "slack_message": "Configured message"}
        self.config = self.root / "config/runtime.json"
        self.config.write_text(json.dumps(self.cfg))

    def test_inactive_entry_point_cannot_submit(self):
        with patch.object(sys, "argv", ["run", "--config", str(self.config), "submit"]), \
             patch.object(runtime, "command") as command:
            with self.assertRaisesRegex(RuntimeError, "inactive"):
                runtime.main()
            command.assert_not_called()

    def test_enabled_configuration_can_submit_without_state_folder(self):
        self.cfg["enabled"] = True
        self.config.write_text(json.dumps(self.cfg))
        (self.root / "state").rmdir()
        with patch.object(sys, "argv", ["run", "--config", str(self.config), "submit"]), \
             patch.object(runtime, "command") as command:
            runtime.main()
            command.assert_called_once()
        self.assertFalse((self.root / "state").exists())

    def test_false_configuration_blocks_all_nqch_actions_even_with_old_flag(self):
        self.cfg["enabled"] = False
        self.config.write_text(json.dumps(self.cfg))
        (self.root / "state/enabled").write_text("enabled\n")
        for action in ("submit", "execute", "health"):
            with self.subTest(action=action), \
                 patch.object(sys, "argv", ["run", "--config", str(self.config), action]), \
                 patch.object(runtime, "command") as command, \
                 patch.object(runtime, "health") as health, \
                 patch.object(runtime.os, "execv") as execute:
                with self.assertRaisesRegex(RuntimeError, "inactive"):
                    runtime.main()
                command.assert_not_called()
                health.assert_not_called()
                execute.assert_not_called()

    def test_trial_submission_propagates_trial_to_slurm(self):
        with patch.object(sys, "argv", ["run", "--config", str(self.config), "submit", "--trial"]), \
             patch.object(runtime, "command") as command:
            runtime.main()
            self.assertIn("--export=ALL,CQT_PIPELINE_TRIAL=1", command.call_args.args[0])

    def test_execute_preserves_runner_failure_without_extra_traceback(self):
        self.cfg["experiments_app"] = str(self.root / "CQT-experiments")
        self.config.write_text(json.dumps(self.cfg))
        scripts = self.root / "CQT-experiments/scripts"
        scripts.mkdir(parents=True)
        (scripts / "scripts_executor.py").write_text('import sys\nprint("runner diagnostic")\nsys.exit(7)\n')
        result = subprocess.run([sys.executable, str(FILES / "runtime.py"), "--config", str(self.config),
                                 "execute", "--trial"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout.strip(), "runner diagnostic")
        self.assertEqual(result.stderr, "")


    def prepare_publish_fixture(self):
        (self.root / "publishing").mkdir()
        report = self.root / "report.pdf"
        report.write_bytes(b"offline fixture")
        return report


    def test_rejected_push_retries_are_bounded(self):
        report = self.prepare_publish_fixture()
        pushes = []
        def command(argv, **kwargs):
            if argv[:2] == ["git", "push"]:
                pushes.append(argv)
                raise subprocess.CalledProcessError(1, argv)
            return subprocess.CompletedProcess(argv, 0, stdout="report.pdf\n")
        with patch.object(runtime, "command", side_effect=command), patch.object(runtime.time, "sleep"):
            with self.assertRaises(subprocess.CalledProcessError):
                runtime.publish(self.root, self.cfg, report, ["abc", "123"])
        self.assertEqual(len(pushes), self.cfg["publish_attempts"])

    def test_failed_publication_does_not_advance_last_seen(self):
        (self.root / "apps/CQT-reporting/report.pdf").write_bytes(b"fake-pdf")
        cfg = {**self.cfg, "publish_enabled": True}
        with patch.object(runtime, "poll", return_value=["abc", "123"]), \
             patch.object(runtime, "command"), \
             patch.object(runtime, "publish", side_effect=RuntimeError("push rejected")):
            with self.assertRaisesRegex(RuntimeError, "push rejected"):
                runtime.report_once(self.root, cfg)
        self.assertFalse((self.root / "state/last-seen.json").exists())

    def test_missing_pdf_does_not_publish_or_advance_last_seen(self):
        cfg = {**self.cfg, "publish_enabled": True}
        with patch.object(runtime, "poll", return_value=["abc", "123"]), \
             patch.object(runtime, "command"), \
             patch.object(runtime, "publish") as publish:
            with self.assertRaisesRegex(RuntimeError, "No PDF was produced"):
                runtime.report_once(self.root, cfg)
            publish.assert_not_called()
        self.assertFalse((self.root / "state/last-seen.json").exists())

    def test_unchanged_metadata_does_not_generate_again(self):
        (self.root / "state/last-seen.json").write_text(json.dumps(["abc", "123"]))
        with patch.object(runtime, "poll", return_value=["abc", "123"]), \
             patch.object(runtime, "command") as command:
            runtime.report_once(self.root, self.cfg)
            command.assert_not_called()

    def test_publisher_without_legacy_files_preserves_remote_files_and_never_force_pushes(self):
        def git(*args, cwd=None):
            return subprocess.run(["git", *args], cwd=cwd, check=True,
                                  text=True, capture_output=True).stdout.strip()
        remote = self.root / "remote.git"
        seed = self.root / "seed"
        git("init", "--bare", str(remote))
        git("clone", str(remote), str(seed))
        git("checkout", "-b", "gh-pages", cwd=seed)
        git("config", "user.name", "Test", cwd=seed)
        git("config", "user.email", "test@example.invalid", cwd=seed)
        (seed / "index.html").write_text("keep this")
        git("add", ".", cwd=seed)
        git("commit", "-m", "baseline", cwd=seed)
        git("push", "origin", "gh-pages", cwd=seed)
        baseline = git("rev-parse", "HEAD", cwd=seed)
        repo = self.root / "publishing"
        git("clone", "--branch", "gh-pages", str(remote), str(repo))
        report = self.root / "report.pdf"
        report.write_bytes(b"offline PDF fixture")
        self.assertEqual(list((self.root / "state").iterdir()), [])
        with patch.object(runtime, "command", wraps=runtime.command) as commands:
            runtime.publish(self.root, self.cfg, report, ["abc", "123"])
            for call in commands.call_args_list:
                self.assertNotIn("--force", call.args[0])
                self.assertNotIn("--force-with-lease", call.args[0])
        self.assertEqual(git("rev-parse", "HEAD^", cwd=repo), baseline)
        self.assertEqual((repo / "index.html").read_text(), "keep this")
        self.assertEqual(git("show", "gh-pages:report.pdf", cwd=remote), "offline PDF fixture")


    def test_report_redeployment_preserves_generated_outputs(self):
        source = self.root / "sources/CQT-reporting-test"
        source.mkdir(parents=True)
        (source / "pyproject.toml").write_text('[project]\ndependencies = ["requests"]\n')
        for relative in ["report.pdf", "report.tex", "reports/latest_report.pdf", "logs/download.log"]:
            old = source / relative
            old.parent.mkdir(parents=True, exist_ok=True)
            old.write_bytes(b"historical tracked output")
            live = self.root / "apps/CQT-reporting" / relative
            live.parent.mkdir(parents=True, exist_ok=True)
            live.write_bytes(b"new deployment output")
        args = [sys.executable, str(FILES / "prepare_reporting.py"), str(self.root), "test", "reporting"]
        subprocess.run(args, check=True, capture_output=True)
        subprocess.run(args, check=True, capture_output=True)
        for relative in ["report.pdf", "report.tex", "reports/latest_report.pdf", "logs/download.log"]:
            self.assertEqual((self.root / "apps/CQT-reporting" / relative).read_bytes(), b"new deployment output")

    def test_source_link_outside_checkout_is_rejected(self):
        source = self.root / "sources/CQT-reporting-test"
        source.mkdir(parents=True)
        (source / "pyproject.toml").write_text('[project]\ndependencies = []\n')
        outside = self.root / "untouched.txt"
        outside.write_text("preserve")
        (source / "external.txt").symlink_to(outside)
        args = [sys.executable, str(FILES / "prepare_reporting.py"), str(self.root), "test"]
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Source link escapes checkout", result.stderr)
        self.assertEqual(outside.read_text(), "preserve")

if __name__ == "__main__":
    unittest.main()
