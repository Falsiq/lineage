from lineage import __version__
from lineage.cli import main


def test_package_exposes_version() -> None:
    assert __version__ == "0.1.0"


def test_empty_cli_invocation_succeeds() -> None:
    assert main([]) == 0
