from pathlib import Path

import pytest

from swiftship import load, reconcile
from swiftship.db import connect


@pytest.fixture
def con():
    return connect(":memory:")


@pytest.fixture
def full(con):
    load.load_folder(con, Path(__file__).parent.parent / "data" / "raw")
    reconcile.reconcile(con)
    return con
