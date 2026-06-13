"""
Tests for sz.cli.
"""

import pytest
from typer.testing import CliRunner

from sz.cli import app

runner = CliRunner()


def test_help_exits_cleanly():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "explore where disk space" in result.output


@pytest.mark.skip(reason="scan command not implemented yet")
def test_scan_command(tmp_path):
    result = runner.invoke(app, ["scan", str(tmp_path)])
    assert result.exit_code == 0
