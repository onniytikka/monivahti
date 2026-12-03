import pytest

from monivahti.cli import main
from monivahti.config import ConfigError, load_watches
from monivahti.plugins import plugin
from tests.fakes import FakeHttp

GOOD = """
[[watch]]
name = "cheap"
source = { type = "http_json", url = "https://example.test/price" }
extract = { type = "fields", fields = { price = "data.0.price" } }
condition = { type = "compare", field = "price", op = "<", value = 3 }
actions = [{ type = "log" }]

[[watch]]
name = "any-change"
source = { type = "http_json", url = "https://example.test/release" }
extract = { type = "fields", fields = { tag = "tag_name" } }
"""


def write(tmp_path, text):
    path = tmp_path / "watches.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_watches(tmp_path):
    cheap, change = load_watches(write(tmp_path, GOOD))
    assert (
        cheap.name == "cheap"
        and cheap.condition["value"] == 3
        and cheap.actions == ({"type": "log"},)
    )
    assert change.condition == {"type": "always"} and change.actions == ()  # the defaults


NAMED = '[[watch]]\nname = "a"\n'
EXTRACT = 'extract = { type = "fields" }\n'


@pytest.mark.parametrize(
    "text, message",
    [
        ('[[watch]]\nsource = { type = "http_json" }', "watch #1 has no name"),
        (NAMED + EXTRACT, "a: source needs a table"),
        (
            NAMED + 'source = { type = "ftp" }\n' + EXTRACT,
            "a: source: unknown source plugin 'ftp'; known: dgt_datex2, digitraffic, feed, "
            "http_json, web_page",
        ),
        (
            NAMED
            + 'source = { type = "http_json" }\n'
            + EXTRACT
            + 'actions = [{ type = "pigeon" }]',
            "a: unknown action plugin 'pigeon'",
        ),
    ],
)
def test_config_errors_say_which_watch_and_why(tmp_path, text, message):
    with pytest.raises(ConfigError, match=message):
        load_watches(write(tmp_path, text))


def test_duplicate_names_are_rejected(tmp_path):
    one = '[[watch]]\nname = "a"\nsource = { type = "http_json" }\nextract = { type = "fields" }\n'
    with pytest.raises(ConfigError, match="unique: a"):
        load_watches(write(tmp_path, one * 2))


def test_plugin_names_are_unique():
    with pytest.raises(ValueError, match="registered twice"):
        plugin("source", "http_json")(lambda params, http: None)


def test_cli_run_stores_and_reports(tmp_path, capsys):
    db = f"sqlite:///{tmp_path / 'm.db'}"
    http = FakeHttp(
        {"data": [{"price": 2}]}, {"tag_name": "v1"}, {"data": [{"price": 2}]}, {"tag_name": "v1"}
    )
    args = ["run", str(write(tmp_path, GOOD)), "--db", db]
    assert main(args, http=http) == 0
    assert main(args, http=http) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == '[cheap] price 2 < 3: {"price": 2}'  # the log action
    assert 'cheap: new (price 2 < 3) {"price": 2}' in out
    assert "cheap: unchanged (the source returned the same data)" in out  # second run


def test_cli_dry_run_and_error_exit_status(tmp_path, capsys):
    http = FakeHttp({"data": []}, {"tag_name": "v1"})
    assert main(["run", str(write(tmp_path, GOOD)), "--dry-run"], http=http) == 1
    out = capsys.readouterr().out
    assert (
        "cheap: error (ExtractError" in out and 'any-change: match (changed) {"tag": "v1"}' in out
    )


def test_cli_bad_config_exits_2(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["run", str(write(tmp_path, '[[watch]]\nname = "a"'))])
    assert exc.value.code == 2
