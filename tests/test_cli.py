from postoffice import cli


def test_main_prints_usage(capsys):
    assert cli.main([]) == 0
    assert "usage" in capsys.readouterr().out
