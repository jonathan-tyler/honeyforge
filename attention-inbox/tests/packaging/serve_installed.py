"""Loopback-only installed composition subject; invoked by the packaging verifier."""

import os
import sys
from pathlib import Path

import uvicorn

import attention_inbox
from attention_inbox.apps.server.composition import create_application


def main() -> None:
    assert attention_inbox.__file__ is not None
    assert "site-packages" in Path(attention_inbox.__file__).parts
    application = create_application(os.environ)

    uvicorn.run(
        application, host="127.0.0.1", port=int(sys.argv[1]), access_log=False, log_level="warning"
    )


if __name__ == "__main__":
    main()
