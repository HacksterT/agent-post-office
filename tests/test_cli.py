import pytest

from postoffice import cli


def test_main_prints_usage(capsys):
    assert cli.main([]) == 0
    assert "usage" in capsys.readouterr().out


def test_shim_help_names_the_channels_flag(capsys):
    with pytest.raises(SystemExit) as exited:
        cli.main(["shim", "--help"])
    assert exited.value.code == 0
    out = capsys.readouterr().out
    assert "--dangerously-load-development-channels server:postoffice" in out
    assert "ignored with -p" in out
