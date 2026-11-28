import json
import os
import sys

import uvicorn

from attention_inbox.components.attention_inbox import AttentionInboxError

from .composition import create_application
from .configuration import ConfigurationError


def main() -> None:
    try:
        application = create_application(os.environ)
    except (ConfigurationError, AttentionInboxError):
        print(json.dumps({"error": "startup_failed"}), file=sys.stderr)
        raise SystemExit(1) from None

    uvicorn.run(application, host="0.0.0.0", port=8080, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
