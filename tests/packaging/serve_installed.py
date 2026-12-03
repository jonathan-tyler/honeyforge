"""Loopback-only installed composition subject; invoked by the packaging verifier."""

import os
import sys
from pathlib import Path

import uvicorn

import honeyforge
from honeyforge.composition import create_application


def main() -> None:
    assert honeyforge.__file__ is not None
    assert "site-packages" in Path(honeyforge.__file__).parts
    application = create_application(os.environ)

    uvicorn.run(
        application, host="127.0.0.1", port=int(sys.argv[1]), access_log=False, log_level="warning"
    )


if __name__ == "__main__":
    main()
