from typer.testing import CliRunner

from spyderweb import __version__
from spyderweb.cli import app

runner = CliRunner()


def test_version():
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_config_prints_effective_settings():
    result = runner.invoke(app, ["config"])
    assert result.exit_code == 0
    assert "arcface_r50" in result.stdout
