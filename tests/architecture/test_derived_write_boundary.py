from __future__ import annotations

from test_write_boundary import check_source


def test_only_derived_store_may_perform_raw_writes() -> None:
    assert check_source("open('/tmp/x', 'w')", "knot_base.adapters.derived_store") == []
    assert check_source("import os\nos.open('x', os.O_WRONLY)", "knot_base.adapters.derived_store") == []
    assert check_source("open('/tmp/x', 'w')", "knot_base.adapters.other") != []
    assert check_source("import os\nos.open('x', os.O_CREAT)", "knot_base.adapters.other") != []


def test_derived_store_cannot_hold_apply_capabilities() -> None:
    assert check_source("from knot_base.ports import ChangeApplier", "knot_base.adapters.derived_store") != []
    assert check_source("from knot_base.ports import ApplyPermit", "knot_base.adapters.derived_store") != []


def test_adapters_import_inward_only() -> None:
    assert check_source("from knot_base.application import inventory", "knot_base.adapters.derived_store") != []
    assert check_source("from knot_base.cli import main", "knot_base.adapters.derived_store") != []
    assert check_source("import tests.fakes", "knot_base.adapters.derived_store") != []
    assert check_source("from knot_base.domain import results", "knot_base.adapters.derived_store") == []
    assert check_source("from knot_base.runtime import paths", "knot_base.adapters.derived_store") == []


def test_dynamic_imports_and_code_execution_stay_blocked() -> None:
    assert check_source("__import__('os')", "knot_base.adapters.derived_store") != []
    assert check_source("eval('1')", "knot_base.adapters.derived_store") != []
