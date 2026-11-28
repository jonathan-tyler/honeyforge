"""Read a disposable subject from a sibling on its private engine network."""

import time
import urllib.error
import urllib.request


def main() -> None:
    request = urllib.request.Request(
        "http://attention:8080/api/v1/snapshot",
        headers={"Authorization": "Bearer disposable-reader"},
    )

    for _ in range(50):
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                print(response.read().decode("utf-8"))
                return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.2)

    raise RuntimeError("Sibling service did not become ready")


if __name__ == "__main__":
    main()
