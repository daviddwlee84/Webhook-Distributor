import pytest

from webhook_distributor import config as c


def test_parse(cfg):
    assert set(cfg.destinations) == {"a", "b", "raw"}
    assert cfg.destinations["b"].timeout == 3
    assert cfg.destinations["raw"].sanitize_mentions is False
    assert cfg.routes["default"] == ("a", "b")
    assert cfg.tokens == {"nas": "t" * 24, "ci": "o" * 24}
    assert len(cfg.rules) == 2


def test_env_expansion():
    cfg = c.from_toml_string(
        '[destinations]\nx = "${URL}"\n[auth]\ntokens = ["${TOK}"]',
        env={"URL": "https://h/1", "TOK": "k" * 20},
    )
    assert cfg.destinations["x"].url == "https://h/1"
    assert cfg.tokens == {"token1": "k" * 20}
    assert cfg.routes["default"] == ("x",)  # implicit default = all


def test_missing_env_var():
    with pytest.raises(c.ConfigError, match=r"\$\{NOPE\}"):
        c.from_toml_string('[destinations]\nx = "${NOPE}"', env={})


def test_empty_token_skipped_means_no_auth():
    cfg = c.from_toml_string('[destinations]\nx = "https://h"\n[auth]\ntokens = {a = "${T}"}', env={"T": ""})
    assert not cfg.auth_enabled


@pytest.mark.parametrize(
    "toml, msg",
    [
        ('[destinations]\nx = "ftp://h"', "http"),
        ('[destinations]\nx = "https://h"\n[routes]\nr = ["y"]', "unknown destination"),
        ('[destinations]\nx = "https://h"\n[[rules]]\nroute = "zz"\nmatch = {a=1}', "unknown route"),
        ('[destinations]\nx = "https://h"\n[[rules]]\nroute = "default"', "match"),
        ('[destinations]\nx = "https://h"\n[auth]\ntokens = {a = "short"}', "too short"),
        ('[destinations]\nx = "https://h"\n[abuse]\nper_ip = "lots"', "invalid rate"),
        ('[destinations]\nx = "https://h"\n[abuse]\nbogus = 1', "unknown keys"),
        ('[destination]\nx = "https://h"', "unknown top-level"),
        ("[destinations]", "empty"),
    ],
)
def test_invalid(toml, msg):
    with pytest.raises(c.ConfigError, match=msg):
        c.from_toml_string(toml, env={})


def test_load_priority(tmp_path):
    (tmp_path / "webhooks.txt").write_text("# comment\nhttps://legacy/1\n\nhttps://legacy/2\n")
    cfg = c.load(base_dir=tmp_path, env={})
    assert [d.url for d in cfg.destinations.values()] == ["https://legacy/1", "https://legacy/2"]
    assert not cfg.auth_enabled

    (tmp_path / c.DEFAULT_TOML).write_text('[destinations]\nt = "https://toml"')
    assert c.load(base_dir=tmp_path, env={}).destinations["t"].url == "https://toml"

    env = {"WD_CONFIG": '[destinations]\ne = "https://env"'}
    assert "e" in c.load(base_dir=tmp_path, env=env).destinations

    assert "w" not in c.load(base_dir=tmp_path, env=env, webhooks=["https://cli"]).destinations
    assert c.load(base_dir=tmp_path, env=env, webhooks=["https://cli"]).destinations["dest1"].url == "https://cli"


def test_load_nothing(tmp_path):
    with pytest.raises(c.ConfigError, match="no configuration"):
        c.load(base_dir=tmp_path, env={})


def test_migrate_roundtrip():
    text = c.legacy_to_toml(["https://a/1", "https://b/2"])
    cfg = c.from_toml_string(text, env={})
    assert cfg.routes["default"] == ("dest1", "dest2")
