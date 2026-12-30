"""Tải trang từ vbpl.vn, chỉ những đường dẫn robots.txt cho phép."""

import re
import time
from collections.abc import Callable
from datetime import date
from html import unescape
from typing import NamedTuple

import httpx
from protego import Protego

BASE = "https://vbpl.vn"
CENTRAL_SITEMAPS = (f"{BASE}/sitemap/1.xml", f"{BASE}/sitemap/2.xml")
USER_AGENT = "research-crawler/0.1"
RETRY_WAITS = (5, 20)
"""Số giây chờ trước lần thử thứ hai và thứ ba."""


class Entry(NamedTuple):
    """Một văn bản trong sitemap."""

    url: str
    modified: date

    @property
    def id(self) -> str:
        """Mã của vbpl.vn, đứng sau `--` ở cuối địa chỉ."""
        found = re.search(r"--([\w-]+)$", self.url)
        if not found:
            raise ValueError(f"địa chỉ không có mã văn bản: {self.url}")
        return found[1]


class Forbidden(Exception):
    """robots.txt không cho tải đường dẫn này."""


class Vbpl:
    def __init__(
        self,
        delay: float = 2.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._http = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=60,
            follow_redirects=True,
            transport=transport,
        )
        self._delay = delay
        self._sleep = sleep
        self._robots: Protego | None = None

    def get(self, url: str) -> str:
        if self._robots is None:
            # Không dùng urllib.robotparser: nó lấy quy tắc khớp đầu tiên, nên "Allow: /" ở đầu
            # file làm mất tác dụng của "Disallow: /api/" bên dưới.
            self._robots = Protego.parse(self._request(f"{BASE}/robots.txt"))
        if not self._robots.can_fetch(url, USER_AGENT):
            raise Forbidden(url)
        return self._request(url)

    def entries(self) -> list[Entry]:
        """Mọi văn bản trung ương có trong sitemap, kèm ngày sửa gần nhất."""
        pattern = r"<loc>([^<]+)</loc>\s*<lastmod>(\d{4}-\d\d-\d\d)"
        return [
            Entry(unescape(url), date.fromisoformat(modified))
            for sitemap in CENTRAL_SITEMAPS
            for url, modified in re.findall(pattern, self.get(sitemap))
        ]

    def _request(self, url: str) -> str:
        for wait in (*RETRY_WAITS, None):
            try:
                response = self._http.get(url)
                response.raise_for_status()
            except httpx.HTTPError as error:
                if wait is None or not _temporary(error):
                    raise
                self._sleep(wait)
            else:
                self._sleep(self._delay)
                return response.text
        raise AssertionError("không tới được đây")


def _temporary(error: httpx.HTTPError) -> bool:
    """Lỗi mạng, quá tải hoặc lỗi máy chủ thì thử lại. Trang không tồn tại thì không."""
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code == 429 or error.response.status_code >= 500
    return True
