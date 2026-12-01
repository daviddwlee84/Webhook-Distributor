"""Azure Functions entry point (Python v2 programming model).

`wd deploy azure` copies this file, host.json and the webhook_distributor
package into the deployment bundle. Configure via the WD_CONFIG app setting.
"""

from webhook_distributor.adapters.azure import build_app

app = build_app()
