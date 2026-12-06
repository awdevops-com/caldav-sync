"""Static checks on the project files. These catch mismatches that only showed
up at runtime before: a setting named one way in the config and another way in
the code, the README or the compose file."""
import os
import py_compile
import re
import subprocess
import tempfile
import unittest

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPTS = ("settings.py", "render_config.py", "list_calendars.py", "clear_calendar.py", "backup.py", "notify.py")


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


class SettingsFilesTests(unittest.TestCase):
    def test_config_yaml_has_every_section_with_safe_defaults(self):
        config = yaml.safe_load(read("config/config.yaml"))
        self.assertEqual(set(config["accounts"]), {"fastmail", "icloud"})
        self.assertIn("calendars", config)
        self.assertEqual(config["sync"]["conflict_resolution"], "fastmail")
        self.assertIs(config["sync"]["metadata"], True)
        self.assertIs(config["backup"]["enabled"], True)
        self.assertIn("ping_url", config["monitoring"])

    def test_config_yaml_uses_https_only(self):
        for account in yaml.safe_load(read("config/config.yaml"))["accounts"].values():
            self.assertTrue(account["url"].startswith("https://"), account["url"])

    def test_config_yaml_holds_no_usernames_or_passwords(self):
        settings_lines = [l for l in read("config/config.yaml").splitlines() if not l.lstrip().startswith("#")]
        text = "\n".join(settings_lines).lower()
        self.assertNotIn("@", text)
        self.assertNotIn("password", text)

    def test_readme_shows_the_credentials_file_layout(self):
        readme = read("README.md")
        self.assertIn("config/credentials.yaml", readme)
        for key in ("fastmail:", "icloud:", "username:", "app_password:", "monitoring:", "ping_url:"):
            self.assertIn(key, readme)

    def test_monitoring_url_lives_in_the_config_file_not_the_credentials(self):
        self.assertIn("load_config().ping_url", read("scripts/notify.py"))
        self.assertNotIn("monitoring", read("scripts/settings.py").split("def load_credentials")[1].split("def ")[0])

    def test_readme_documents_every_command(self):
        readme = read("README.md")
        for command in ("list-calendars", "clear-calendar", "--allow-fastmail", "--force",
                        "sync backup", "unit-tests", "tests/integration/run.sh"):
            self.assertIn(command, readme)

    def test_render_script_reads_both_yaml_files_through_settings(self):
        self.assertIn("from settings import", read("scripts/render_config.py"))
        self.assertIn("/config/credentials.yaml", read("scripts/settings.py"))
        self.assertIn("/config/config.yaml", read("scripts/settings.py"))

    def test_entrypoint_renders_config_into_tmpfs_and_uses_it(self):
        entrypoint = read("entrypoint.sh")
        self.assertIn("/app/render_config.py", entrypoint)
        self.assertIn("RENDERED=/tmp/vdirsyncer.config", entrypoint)
        self.assertIn('vdirsyncer --config "$RENDERED"', entrypoint)

    def test_entrypoint_backs_up_before_it_syncs(self):
        entrypoint = read("entrypoint.sh")
        self.assertLess(entrypoint.index("backup.py --if-due"), entrypoint.index('"$RENDERED" sync'))

    def test_a_failed_backup_skips_the_sync(self):
        entrypoint = read("entrypoint.sh")
        failed = entrypoint.index("if ! out=$(python3 /app/backup.py --if-due")
        branch = entrypoint[failed:entrypoint.index("elif", failed)]
        self.assertIn("continue", branch)

    def test_healthcheck_reads_the_stamp_the_loop_writes(self):
        self.assertIn('STAMP="${HEALTH_STAMP_FILE:-/tmp/last-sync-ok}"', read("entrypoint.sh"))
        self.assertIn('STAMP="${HEALTH_STAMP_FILE:-/tmp/last-sync-ok}"', read("healthcheck.sh"))


class GitignoreTests(unittest.TestCase):
    def test_credentials_and_backups_are_never_committed(self):
        lines = read(".gitignore").splitlines()
        self.assertIn("config/credentials.*", lines)
        self.assertIn("backups/", lines)
        self.assertIn("logs/", lines)


class ComposeAndDockerfileTests(unittest.TestCase):
    def setUp(self):
        self.compose = yaml.safe_load(read("docker-compose.yml"))
        self.sync = self.compose["services"]["sync"]

    def test_config_logs_and_backups_are_bind_mounted_from_the_project(self):
        volumes = self.sync["volumes"]
        self.assertIn("./config:/config:ro", volumes)
        self.assertIn("./logs:/logs", volumes)
        self.assertIn("./backups:/backups", volumes)
        self.assertNotIn("secrets", read("docker-compose.yml"))

    def test_container_is_hardened(self):
        self.assertIs(self.sync["read_only"], True)
        self.assertEqual(self.sync["cap_drop"], ["ALL"])
        self.assertIn("no-new-privileges:true", self.sync["security_opt"])

    def test_docker_log_size_is_capped(self):
        options = self.sync["logging"]["options"]
        self.assertIn("max-size", options)
        self.assertIn("max-file", options)

    def test_unit_test_service_only_runs_on_request(self):
        tests = self.compose["services"]["unit-tests"]
        self.assertEqual(tests["profiles"], ["test"])
        self.assertIn(".:/src:ro", tests["volumes"])

    def test_container_runs_as_an_unprivileged_fixed_uid(self):
        dockerfile = read("Dockerfile")
        self.assertIn("--uid 10001", dockerfile)
        self.assertIn("USER caldav", dockerfile)

    def test_base_image_is_pinned_by_digest(self):
        self.assertRegex(read("Dockerfile"), r"(?m)^FROM python:[\w.-]+@sha256:[0-9a-f]{64}$")

    def test_every_dependency_is_pinned_with_hashes(self):
        self.assertIn("--require-hashes -r /tmp/requirements.txt", read("Dockerfile"))
        requirements = read("requirements.txt")
        packages = re.findall(r"(?m)^([A-Za-z0-9_.-]+)==[\w.]+ \\$", requirements)
        self.assertIn("vdirsyncer", packages)
        self.assertIn("pyyaml", packages)
        blocks = re.split(r"(?m)^(?=[A-Za-z])", requirements)
        for block in filter(str.strip, blocks):
            self.assertIn("--hash=sha256:", block, block.splitlines()[0])

    def test_requirements_lock_matches_requirements_in(self):
        wanted = dict(l.split("==") for l in read("requirements.in").split() if "==" in l)
        locked = dict(re.findall(r"(?m)^([A-Za-z0-9_.-]+)==([\w.]+) \\$", read("requirements.txt")))
        for package, version in wanted.items():
            self.assertEqual(locked.get(package), version, package)

    def test_image_ships_every_script_and_a_healthcheck(self):
        dockerfile = read("Dockerfile")
        for name in SCRIPTS:
            self.assertIn(f"scripts/{name}", dockerfile)
        self.assertIn("HEALTHCHECK", dockerfile)
        self.assertIn("healthcheck.sh", dockerfile)


class ScriptSyntaxTests(unittest.TestCase):
    def test_shell_scripts_pass_a_syntax_check(self):
        for shell, name in (("bash", "entrypoint.sh"), ("sh", "healthcheck.sh"), ("bash", "tests/integration/run.sh")):
            result = subprocess.run([shell, "-n", os.path.join(ROOT, name)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, f"{name}: {result.stderr}")

    def test_python_scripts_compile(self):
        # Compile into a temporary folder: the source may be read-only (it is in
        # `docker compose run unit-tests`), and this leaves no __pycache__ behind.
        with tempfile.TemporaryDirectory() as tmp:
            for name in SCRIPTS:
                py_compile.compile(os.path.join(ROOT, "scripts", name),
                                   cfile=os.path.join(tmp, name + "c"), doraise=True)

    def test_ci_workflow_runs_both_suites(self):
        workflow = yaml.safe_load(read(".github/workflows/tests.yml"))
        steps = str(workflow["jobs"])
        self.assertIn("unittest discover -s tests/unit", steps)
        self.assertIn("tests/integration/run.sh", steps)


if __name__ == "__main__":
    unittest.main()
