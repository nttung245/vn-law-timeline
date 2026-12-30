"""Tải trang từ vbpl.vn, chỉ những đường dẫn robots.txt cho phép."""

import re
import time
from collections.abc import Callable
from html import unescape

import httpx
from protego import Protego

BASE = "https://vbpl.vn"
CENTRAL_SITEMAPS = (f"{BASE}/sitemap/1.xml", f"{BASE}/sitemap/2.xml")
USER_AGENT = "research-crawler/0.1"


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

    def document_urls(self) -> list[str]:
        """Địa chỉ mọi văn bản trung ương có trong sitemap."""
        pages = (self.get(sitemap) for sitemap in CENTRAL_SITEMAPS)
        return [unescape(u) for page in pages for u in re.findall(r"<loc>(.*?)</loc>", page)]

    def _request(self, url: str) -> str:
        response = self._http.get(url)
        response.raise_for_status()
        self._sleep(self._delay)
        return response.text
