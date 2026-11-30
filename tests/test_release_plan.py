"""The release workflow runs on a GitHub runner with Python 3.11 or later."""

import runpy
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.version_info < (3, 11), reason="CI helper uses tomllib"
)


@pytest.fixture
def release_tag():
    script = Path(__file__).resolve().parents[1] / ".github/scripts/release_plan.py"
    return runpy.run_path(str(script))["release_tag"]


@pytest.mark.parametrize(
    "current,notes,feature,expected",
    [
        ("0.5.0", "previous", False, ""),
        ("0.6.0", "new", True, "v0.6.0"),
        ("0.5.1", "new", False, "v0.5.1"),
        ("1.0.0", "migration", True, "v1.0.0"),
    ],
)
def test_release_decision(release_tag, current, notes, feature, expected):
    assert release_tag("0.5.0", current, "previous", notes, feature) == expected


@pytest.mark.parametrize(
    "current,notes,feature",
    [
        ("0.5.0", "previous", True),
        ("0.5.0", "new", False),
        ("0.5.1", "new", True),
        ("0.6.0", "previous", True),
        ("0.6.0", "  ", True),
        ("0.4.0", "new", False),
        ("0.7.0", "new", True),
        ("0.06.0", "new", True),
    ],
)
def test_invalid_release(release_tag, current, notes, feature):
    with pytest.raises(ValueError):
        release_tag("0.5.0", current, "previous", notes, feature)
