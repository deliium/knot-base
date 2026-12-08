from __future__ import annotations

from pathlib import Path

from knot_base.domain.results import Err
from knot_base.runtime.vault_coordination import LeaseError, check_pending, open_vault_lease


def test_exclusive_lease_serializes_cooperating_processes(tmp_path: Path) -> None:
    with open_vault_lease(tmp_path, mode="exclusive") as lease:
        try:
            with open_vault_lease(tmp_path, mode="exclusive"):
                raise AssertionError("a second exclusive lease must not succeed")
        except LeaseError as exc:
            assert exc.code == "BUSY"
        assert check_pending(lease.descriptor).value is False  # type: ignore[union-attr]


def test_reserved_name_presence_is_reported(tmp_path: Path) -> None:
    (tmp_path / ".kb-txn").mkdir()
    with open_vault_lease(tmp_path, mode="shared") as lease:
        assert check_pending(lease.descriptor).value is True  # type: ignore[union-attr]


def test_symlinked_reserved_name_is_unsafe(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir()
    (tmp_path / ".kb-txn").symlink_to(target)
    with open_vault_lease(tmp_path, mode="shared") as lease:
        result = check_pending(lease.descriptor)
        assert isinstance(result, Err)
