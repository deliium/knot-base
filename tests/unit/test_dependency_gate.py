from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import check_dependencies as gate  # noqa: E402

TODAY = "2026-12-04"


def make_wheel(
    directory: Path,
    name: str,
    version: str,
    *,
    requires: tuple[str, ...] = (),
    license_expr: str = "MIT",
    filename: str | None = None,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    filename = filename or f"{name}-{version}-py3-none-any.whl"
    path = directory / filename
    metadata = (
        "Metadata-Version: 2.4\n"
        f"Name: {name}\n"
        f"Version: {version}\n"
        f"License-Expression: {license_expr}\n" + "".join(f"Requires-Dist: {item}\n" for item in requires)
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{name}-{version}.dist-info/METADATA", metadata)
    return path


def record(name: str, version: str, digest: str, *, role: str = "dev", **overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "name": name,
        "version": version,
        "role": role,
        "filename": f"{name}-{version}-py3-none-any.whl",
        "sha256": digest,
        "requires": [],
        "source_url": "https://example.invalid/source",
        "license_url": "https://example.invalid/license",
        "spdx_declared": "MIT",
        "spdx_concluded": "MIT",
        "osi_approved": True,
        "osi_evidence": "https://opensource.org/licenses/MIT",
        "maintenance": {"status": "active", "reviewed": TODAY, "evidence": "https://example.invalid"},
        "compatibility": "compatible",
        "obligations": "retain notice",
        "reviewer": "test",
        "reviewed": TODAY,
        "bundled": [],
    }
    value.update(overrides)
    return value


def lock_line(name: str, version: str, digest: str) -> str:
    return f"{name}=={version} --hash=sha256:{digest}"


PLATFORMS = {
    "platforms": {
        "linux-test": {
            "architecture": "x86_64",
            "python_minor": "3.12",
            "python_implementation": "CPython",
        }
    }
}


def digest_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class LicenseExpressionTests(unittest.TestCase):
    def test_or_selection_is_reviewed(self) -> None:
        self.assertEqual(gate.validate_spdx("Apache-2.0 OR BSD-2-Clause", "Apache-2.0", exception_reviewed=False), [])
        self.assertTrue(
            gate.validate_spdx("Apache-2.0 OR BSD-2-Clause", "Apache-2.0 OR BSD-2-Clause", exception_reviewed=False)
        )

    def test_and_requires_every_term(self) -> None:
        self.assertTrue(gate.validate_spdx("MIT AND Apache-2.0", "MIT", exception_reviewed=False))
        self.assertEqual(gate.validate_spdx("MIT AND Apache-2.0", "MIT AND Apache-2.0", exception_reviewed=False), [])

    def test_with_requires_explicit_review(self) -> None:
        self.assertTrue(
            gate.validate_spdx(
                "GPL-2.0-only WITH Classpath-exception-2.0",
                "GPL-2.0-only",
                exception_reviewed=False,
            )
        )
        self.assertEqual(
            gate.validate_spdx(
                "GPL-2.0-only WITH Classpath-exception-2.0",
                "GPL-2.0-only",
                exception_reviewed=True,
            ),
            [],
        )

    def test_unknown_license_is_blocked(self) -> None:
        self.assertTrue(gate.validate_spdx("NOASSERTION", "MIT", exception_reviewed=False))
        self.assertTrue(gate.validate_spdx("LicenseRef-private", "LicenseRef-private", exception_reviewed=False))


class MaintenanceTests(unittest.TestCase):
    def test_missing_or_expired_evidence_fails(self) -> None:
        base = record("alpha", "1.0", "0" * 64)
        missing = dict(base)
        missing.pop("maintenance")
        self.assertTrue(gate.validate_record(missing))
        expired = dict(base)
        expired["maintenance"] = {"status": "active", "reviewed": "2020-01-01", "evidence": "x"}
        codes = {issue.code for issue in gate.validate_record(expired)}
        self.assertIn("MAINTENANCE_EVIDENCE_EXPIRED", codes)


class ArtifactGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.wheelhouse = self.base / "wheels"

    def _ledger(self, *records: dict[str, object]) -> dict[str, object]:
        return {"schema_version": 1, "platform": "linux-test", "artifacts": list(records)}

    def test_valid_closure_passes(self) -> None:
        alpha = make_wheel(self.wheelhouse, "alpha", "1.0", requires=("beta>=1",))
        beta = make_wheel(self.wheelhouse, "beta", "1.0")
        lock = {
            "alpha": gate.LockEntry("alpha", "1.0", digest_of(alpha)),
            "beta": gate.LockEntry("beta", "1.0", digest_of(beta)),
        }
        ledger = self._ledger(
            record("alpha", "1.0", digest_of(alpha), requires=["beta"]),
            record("beta", "1.0", digest_of(beta)),
        )
        empty_bootstrap = self.base / "empty-bootstrap"
        empty_bootstrap.mkdir()
        self.assertEqual(
            gate.check_artifacts("linux-test", PLATFORMS, lock, ledger, self.wheelhouse, bootstrap_dir=empty_bootstrap),
            [],
        )

    def test_wrong_platform_is_rejected(self) -> None:
        wheel = make_wheel(self.wheelhouse, "alpha", "1.0", filename="alpha-1.0-py3-none-win_amd64.whl")
        lock = {"alpha": gate.LockEntry("alpha", "1.0", digest_of(wheel))}
        ledger = self._ledger(record("alpha", "1.0", digest_of(wheel), filename=wheel.name))
        codes = {issue.code for issue in gate.check_artifacts("linux-test", PLATFORMS, lock, ledger, self.wheelhouse)}
        self.assertIn("PLATFORM_MISMATCH", codes)

    def test_missing_transitive_component_fails(self) -> None:
        alpha = make_wheel(self.wheelhouse, "alpha", "1.0", requires=("beta>=1",))
        lock = {"alpha": gate.LockEntry("alpha", "1.0", digest_of(alpha))}
        ledger = self._ledger(record("alpha", "1.0", digest_of(alpha), requires=["beta"]))
        codes = {issue.code for issue in gate.check_artifacts("linux-test", PLATFORMS, lock, ledger, self.wheelhouse)}
        self.assertIn("CLOSURE_INCOMPLETE", codes)

    def test_unreviewed_bootstrap_wheel_fails(self) -> None:
        wheel = make_wheel(self.wheelhouse, "alpha", "1.0")
        bootstrap = self.base / "bootstrap"
        reviewed = make_wheel(bootstrap, "pip", "25.0.1")
        make_wheel(bootstrap, "pip", "26.0.0")
        lock = {"alpha": gate.LockEntry("alpha", "1.0", digest_of(wheel))}
        ledger = self._ledger(record("alpha", "1.0", digest_of(wheel)))
        codes = {
            issue.code
            for issue in gate.check_artifacts(
                "linux-test", PLATFORMS, lock, ledger, self.wheelhouse, bootstrap_dir=bootstrap
            )
        }
        self.assertIn("BOOTSTRAP_UNREVIEWED", codes)
        self.assertNotEqual(digest_of(reviewed), digest_of(reviewed.with_name("pip-26.0.0-py3-none-any.whl")))

    def test_hash_mismatch_fails(self) -> None:
        make_wheel(self.wheelhouse, "alpha", "1.0")
        lock = {"alpha": gate.LockEntry("alpha", "1.0", "0" * 64)}
        ledger = self._ledger(record("alpha", "1.0", "0" * 64))
        codes = {issue.code for issue in gate.check_artifacts("linux-test", PLATFORMS, lock, ledger, self.wheelhouse)}
        self.assertIn("HASH_MISMATCH", codes)

    def test_bootstrap_rejects_before_pip(self) -> None:
        project = self.base / "project"
        (project / "tools").mkdir(parents=True)
        (project / "requirements" / "locks").mkdir(parents=True)
        (project / "requirements" / "licensing").mkdir(parents=True)
        (project / "tools" / "bootstrap-offline.sh").write_text(
            (ROOT / "tools" / "bootstrap-offline.sh").read_text(encoding="utf-8"), encoding="utf-8"
        )
        (project / "tools" / "check_dependencies.py").write_text(
            (ROOT / "tools" / "check_dependencies.py").read_text(encoding="utf-8"), encoding="utf-8"
        )
        wheel = make_wheel(self.wheelhouse, "alpha", "1.0")
        lock = lock_line("alpha", "1.0", "0" * 64) + "\n"
        (project / "requirements" / "locks" / "linux-test.txt").write_text(lock, encoding="utf-8")
        (project / "requirements" / "platforms.json").write_text(json.dumps(PLATFORMS), encoding="utf-8")
        ledger = self._ledger(record("alpha", "1.0", "0" * 64))
        (project / "requirements" / "licensing" / "linux-test.json").write_text(json.dumps(ledger), encoding="utf-8")

        spy = self.base / "spy.log"
        wrapper = self.base / "python-spy"
        wrapper.write_text(f'#!/bin/sh\necho "$@" >> {spy}\nexec {sys.executable} "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
        env = dict(os.environ)
        env["KB_PYTHON"] = str(wrapper)
        env["TMPDIR"] = str(self.base)
        completed = subprocess.run(
            [
                "bash",
                str(project / "tools" / "bootstrap-offline.sh"),
                "linux-test",
                str(self.wheelhouse),
                str(self.base / "venv"),
            ],
            env=env,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(completed.returncode, 0)
        calls = spy.read_text(encoding="utf-8") if spy.exists() else ""
        self.assertNotIn("-m venv", calls)
        self.assertNotIn("-m pip", calls)
        self.assertFalse((self.base / "venv").exists())
        self.assertNotEqual(digest_of(wheel), "0" * 64)


class FakeDistribution:
    def __init__(
        self,
        name: str,
        version: str,
        files: tuple[str, ...] = (),
        requires: tuple[str, ...] = (),
    ) -> None:
        self.metadata = {"Name": name}
        self.version = version
        self.files = [importlib.metadata.PackagePath(item) for item in files]
        self.requires = list(requires)

    def locate_file(self, path: importlib.metadata.PackagePath) -> Path:
        return ROOT / str(path)


class InstalledGateTests(unittest.TestCase):
    def test_installed_extras_are_rejected(self) -> None:
        ledger = {
            "schema_version": 1,
            "platform": "linux-test",
            "artifacts": [record("alpha", "1.0", "a" * 64)],
        }
        lock = {"alpha": gate.LockEntry("alpha", "1.0", "a" * 64)}
        fake = [FakeDistribution("alpha", "1.0"), FakeDistribution("rogue", "9.9")]
        with mock.patch("importlib.metadata.distributions", return_value=fake):
            codes = {issue.code for issue in gate.check_installed("linux-test", PLATFORMS, lock, ledger)}
        self.assertIn("INSTALLED_EXTRA", codes)

    def test_installed_parent_drift_is_rejected(self) -> None:
        ledger = {
            "schema_version": 1,
            "platform": "linux-test",
            "artifacts": [
                record("alpha", "1.0", "a" * 64, requires=["beta>=2"]),
                record("beta", "2.0", "b" * 64),
                record("gamma", "1.0", "c" * 64),
            ],
        }
        lock = {
            "alpha": gate.LockEntry("alpha", "1.0", "a" * 64),
            "beta": gate.LockEntry("beta", "2.0", "b" * 64),
            "gamma": gate.LockEntry("gamma", "1.0", "c" * 64),
        }
        fake = [
            FakeDistribution("alpha", "1.0", requires=["gamma>=1"]),
            FakeDistribution("beta", "2.0"),
            FakeDistribution("gamma", "1.0"),
        ]
        with mock.patch("importlib.metadata.distributions", return_value=fake):
            codes = {issue.code for issue in gate.check_installed("linux-test", PLATFORMS, lock, ledger)}
        self.assertIn("INSTALLED_DRIFT", codes)

    def test_unreviewed_native_link_is_rejected(self) -> None:
        self.assertEqual(gate.check_native_links(["libc.so.6", "libweird.so"], []), ["libweird.so"])
        self.assertEqual(gate.check_native_links(["libweird.so"], ["libweird.so"]), [])


class SbomTests(unittest.TestCase):
    def test_sbom_is_byte_stable_for_shuffled_input(self) -> None:
        first = record("alpha", "1.0", "a" * 64)
        second = record("beta", "2.0", "b" * 64)
        one = gate.build_sbom({"artifacts": [first, second]}, "linux-test", 315532800)
        two = gate.build_sbom({"artifacts": [second, first]}, "linux-test", 315532800)
        self.assertEqual(
            json.dumps(one, indent=2, sort_keys=True),
            json.dumps(two, indent=2, sort_keys=True),
        )
        self.assertEqual(one["spdxVersion"], "SPDX-2.3")


if __name__ == "__main__":
    unittest.main()
