import re
import time
from threading import Lock
from urllib.parse import urlsplit

import requests

REPOSITORY = "helmerzNL/HitRadar"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


def version_parts(tag):
    match = TAG.fullmatch(tag)
    return tuple(map(int, match.groups())) if match else ()


def latest_release():
    response = requests.get(
        f"{RELEASES}/latest",
        headers={"User-Agent": "HitRadar-update-check"},
        timeout=5,
        allow_redirects=False,
    )
    if response.status_code == 404:
        return None
    if response.is_redirect:
        where = urlsplit(response.headers["Location"])
        if where.scheme not in {"", "https"} or where.netloc not in {"", "github.com"}:
            raise ValueError("Unrecognized release redirect host")
        base = f"/{REPOSITORY}/releases"
        if where.path.casefold().rstrip("/") == base.casefold():
            return None
        prefix = f"{base}/tag/"
        tag = where.path[len(prefix) :]
        if where.path.casefold().startswith(prefix.casefold()) and version_parts(tag):
            return tag
        raise ValueError("Unrecognized release redirect path")
    raise ValueError(f"GitHub returned HTTP {response.status_code}")


class ReleaseCheck:
    def __init__(self, current, enabled, logger, fetch=latest_release, clock=time.monotonic):
        self.current = f"v{current}"
        self.enabled = enabled
        self.logger = logger
        self.fetch = fetch
        self.clock = clock
        self.lock = Lock()
        self.tag = None
        self.error = None
        self.retry_at = 0

    def status(self):
        with self.lock:
            if self.enabled and self.clock() >= self.retry_at:
                try:
                    self.tag = self.fetch()
                    self.error = None
                except (requests.RequestException, ValueError) as error:
                    self.error = (
                        type(error).__name__ if isinstance(error, requests.RequestException) else str(error)
                    )
                    self.logger.warning("GitHub update check failed: %s", self.error)
                self.retry_at = self.clock() + (600 if self.error else 21600)
            available = bool(
                self.enabled and self.tag and version_parts(self.tag) > version_parts(self.current)
            )
            return {
                "enabled": self.enabled,
                "current": self.current,
                "latest": self.tag,
                "available": available,
                "url": f"{RELEASES}/tag/{self.tag}" if available else None,
                "error": self.error,
            }
