from lineage import __version__
from lineage.cli import build_parser


def test_package_exposes_version() -> None:
    assert __version__ == "0.1.0"


def test_cli_exposes_engine_commands() -> None:
    help_text = build_parser().format_help()

    assert "init" in help_text
    assert "resolve" in help_text
    assert "rpc" in help_text
