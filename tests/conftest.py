import pytest

from webhook_distributor import config as config_mod

TOKEN = "t" * 24
OTHER = "o" * 24

TOML = f"""
[auth]
tokens = {{ nas = "{TOKEN}", ci = "{OTHER}" }}

[destinations]
a = "https://discord.example/api/webhooks/1/aaa"
b = {{ url = "https://discord.example/api/webhooks/2/bbb", timeout = 3 }}
raw = {{ url = "https://other.example/hook", sanitize_mentions = false }}

[routes]
default = ["a", "b"]
alerts = ["a"]
raw = ["raw"]

[[rules]]
route = "alerts"
match = {{ username = "risk-bot" }}

[[rules]]
route = "raw"
match_regex = {{ "embeds.0.title" = "^RAW" }}

[abuse]
per_ip = "1000/minute"
duplicate = "1000/minute"
"""


@pytest.fixture
def cfg():
    return config_mod.from_toml_string(TOML)


def make_cfg(extra_abuse: str = "", toml: str = TOML):
    if extra_abuse:
        toml = toml.split("[abuse]")[0] + "[abuse]\n" + extra_abuse
    return config_mod.from_toml_string(toml)
