"""Wait for the public ProcureFlow health endpoints during smoke tests."""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


@dataclass(frozen=True)
class Target:
    name: str
    url: str


TARGETS = (
    Target("api", os.getenv("PROCUREFLOW_API_HEALTH_URL", "http://localhost:8000/health/ready")),
    Target("web", os.getenv("PROCUREFLOW_WEB_HEALTH_URL", "http://localhost:3000/api/health")),
)


def is_healthy(target: Target) -> bool:
    try:
        with urlopen(target.url, timeout=3) as response:  # noqa: S310 - fixed local smoke URLs
            payload = json.load(response)
            return response.status == 200 and payload.get("status") == "ok"
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError):
        return False


def main() -> int:
    timeout_seconds = float(os.getenv("PROCUREFLOW_SMOKE_TIMEOUT_SECONDS", "120"))
    deadline = time.monotonic() + timeout_seconds
    pending = {target.name: target for target in TARGETS}

    while pending and time.monotonic() < deadline:
        for name, target in tuple(pending.items()):
            if is_healthy(target):
                print(f"{name} is healthy at {target.url}")
                pending.pop(name)
        if pending:
            time.sleep(2)

    if pending:
        print(f"Timed out waiting for: {', '.join(sorted(pending))}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

