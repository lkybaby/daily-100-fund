"""Unit tests for the zero-dependency doctor onboarding check."""

import unittest

from workflows.cli import _scheduler_template_for_os, build_doctor_report


class TestCliDoctor(unittest.TestCase):
    def test_scheduler_template_mapping(self) -> None:
        self.assertEqual(_scheduler_template_for_os("Darwin"), "ops/install_macos_launchd.sh")
        self.assertEqual(_scheduler_template_for_os("Windows"), "ops/windows_task_scheduler.ps1")
        self.assertEqual(_scheduler_template_for_os("Linux"), "ops/crontab.example")

    def test_build_doctor_report_structure(self) -> None:
        report = build_doctor_report()
        self.assertTrue(report["ok"])
        self.assertIn("python", report)
        self.assertIn("platform", report)
        self.assertIn("config", report)
        self.assertIn("providers", report)
        self.assertIn("state", report)
        self.assertIsInstance(report["next_steps"], list)
        self.assertTrue(any("run --dry-run" in step for step in report["next_steps"]))


if __name__ == "__main__":
    unittest.main()
