"""Send a test message through a running distributor using python-discord-webhook.

    uv run python debug.py                                          # http://127.0.0.1:3128
    uv run python debug.py --url http://127.0.0.1:3128/hook/<token>/alerts
    uv run python debug.py --url https://<app>.azurewebsites.net/hook/<token> --content "@everyone hi"
"""

from discord_webhook import DiscordWebhook
import tyro


def main(url: str = "http://127.0.0.1:3128", content: str = "test from webhook-distributor debug.py") -> None:
    res = DiscordWebhook(url=url, content=content, tts=False).execute()
    print(res.status_code, res.text)


if __name__ == "__main__":
    tyro.cli(main)
