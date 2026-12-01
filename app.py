"""Backwards-compatible entry point.

`python app.py [--host ...] [--port ...] [--webhooks ...]` keeps working and is
equivalent to `wd serve ...`. Any `wd` subcommand also works: `python app.py config validate`.
"""

from webhook_distributor.cli import main

if __name__ == "__main__":
    main()
