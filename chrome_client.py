"""
chrome_client.py - Selenium-based Chrome controller.
Attaches to an already-running Chrome via remote debugging.
"""

import base64
import logging
import time
import urllib.request
import json as _json
from dataclasses import dataclass, field
from typing import Optional

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options

try:
    from bs4 import BeautifulSoup
    _BS4_AVAILABLE = True
except ImportError:
    _BS4_AVAILABLE = False

logger = logging.getLogger(__name__)


class ChromeConnectionError(Exception):
    """Raised when we cannot attach to Chrome's remote debugging port."""


@dataclass
class TabInfo:
    target_id: str
    title: str
    url: str
    window_handle: Optional[str] = field(default=None, repr=False)

    def display_text(self) -> str:
        short_url = self.url if len(self.url) <= 80 else self.url[:77] + "..."
        return f"{self.title}  —  {short_url}"


class ChromeClient:
    """Manages connection to a Chrome instance running with --remote-debugging-port."""

    def __init__(self, host: str = "127.0.0.1", port: int = 9222):
        self.host = host
        self.port = port
        self._driver: Optional[webdriver.Chrome] = None

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """
        Attach Selenium to the already-running Chrome.
        Raises ChromeConnectionError on failure.
        """
        try:
            options = Options()
            options.add_experimental_option(
                "debuggerAddress", f"{self.host}:{self.port}"
            )
            options.page_load_strategy = "none"  # don't block on page load
            self._driver = webdriver.Chrome(options=options)
            # Quick sanity check
            _ = self._driver.current_url
        except WebDriverException as exc:
            self._driver = None
            raise ChromeConnectionError(
                f"Cannot connect to Chrome at {self.host}:{self.port}.\n"
                f"Make sure Chrome is running with:\n"
                f"  chrome.exe --remote-debugging-port={self.port} "
                f"--user-data-dir=C:\\ChromeDebugProfile\n"
                f"Detail: {exc}"
            ) from exc

    def disconnect(self) -> None:
        """Quit the Selenium session (does NOT close Chrome itself)."""
        if self._driver is not None:
            try:
                self._driver.quit()
            except Exception:
                pass
            finally:
                self._driver = None

    @property
    def driver(self) -> webdriver.Chrome:
        if self._driver is None:
            raise ChromeConnectionError("Not connected. Call connect() first.")
        return self._driver

    def is_connected(self) -> bool:
        if self._driver is None:
            return False
        try:
            _ = self._driver.current_url
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Tab enumeration
    # ------------------------------------------------------------------

    def list_tabs(self) -> list[TabInfo]:
        """
        Return list of open page tabs.
        Primary: HTTP GET /json/list  (most reliable)
        Fallback: CDP Target.getTargets
        """
        try:
            return self._list_tabs_http()
        except Exception as exc:
            logger.warning("HTTP tab list failed (%s), falling back to CDP", exc)
            return self._list_tabs_cdp()

    def _list_tabs_http(self) -> list[TabInfo]:
        url = f"http://{self.host}:{self.port}/json/list"
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = _json.loads(resp.read().decode())
        tabs = []
        for item in data:
            if item.get("type") != "page":
                continue
            tabs.append(TabInfo(
                target_id=item.get("id", ""),
                title=item.get("title", "(no title)"),
                url=item.get("url", ""),
            ))
        return tabs

    def _list_tabs_cdp(self) -> list[TabInfo]:
        result = self.driver.execute_cdp_cmd("Target.getTargets", {})
        tabs = []
        for t in result.get("targetInfos", []):
            if t.get("type") != "page":
                continue
            tabs.append(TabInfo(
                target_id=t.get("targetId", ""),
                title=t.get("title", "(no title)"),
                url=t.get("url", ""),
            ))
        return tabs

    # ------------------------------------------------------------------
    # Tab switching
    # ------------------------------------------------------------------

    def switch_to_tab(self, tab: TabInfo) -> bool:
        """
        Switch the WebDriver focus to the given tab.
        Uses CDP activateTarget + URL-matching across window_handles.
        Returns True on success.
        """
        try:
            # Step 1: Bring tab to foreground in Chrome
            self.driver.execute_cdp_cmd(
                "Target.activateTarget", {"targetId": tab.target_id}
            )
            time.sleep(0.3)

            # Step 2: Find matching window handle by URL
            for handle in self.driver.window_handles:
                self.driver.switch_to.window(handle)
                if self.driver.current_url == tab.url:
                    return True

            # If no exact match found (handles may be incomplete),
            # stay on whatever handle we last switched to and navigate
            logger.warning(
                "No handle matched URL %s; will navigate directly.", tab.url
            )
            return False
        except Exception as exc:
            logger.warning("switch_to_tab failed: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def navigate(
        self,
        url: str,
        wait_timeout: float = 15.0,
        extra_wait: float = 1.5,
    ) -> None:
        """
        Navigate to url and wait for document.readyState == 'complete'.
        Raises TimeoutException if the page doesn't finish loading in time.
        """
        self.driver.get(url)
        deadline = time.time() + wait_timeout
        while time.time() < deadline:
            try:
                state = self.driver.execute_script("return document.readyState")
                if state == "complete":
                    break
            except WebDriverException:
                pass
            time.sleep(0.3)
        else:
            raise TimeoutException(
                f"Page '{url}' did not reach readyState=complete within {wait_timeout}s"
            )
        time.sleep(extra_wait)

    # ------------------------------------------------------------------
    # Page info
    # ------------------------------------------------------------------

    def get_current_title(self) -> str:
        try:
            return self.driver.title or "(no title)"
        except Exception:
            return "(no title)"

    def get_current_url(self) -> str:
        try:
            return self.driver.current_url or ""
        except Exception:
            return ""

    # ------------------------------------------------------------------
    # MHTML export
    # ------------------------------------------------------------------

    def capture_mhtml(self) -> str:
        """
        Capture the current page as MHTML using CDP Page.captureSnapshot.
        Returns the MHTML string (NOT base64-encoded; ready to write directly).
        """
        result = self.driver.execute_cdp_cmd("Page.captureSnapshot", {"format": "mhtml"})
        return result["data"]

    # ------------------------------------------------------------------
    # PDF export
    # ------------------------------------------------------------------

    def capture_pdf(self) -> bytes:
        """
        Print the current page to PDF using CDP Page.printToPDF.
        Returns raw PDF bytes.
        """
        result = self.driver.execute_cdp_cmd(
            "Page.printToPDF",
            {"printBackground": True, "preferCSSPageSize": True},
        )
        return base64.b64decode(result["data"])

    # ------------------------------------------------------------------
    # Link extraction
    # ------------------------------------------------------------------

    def extract_links(self) -> list[str]:
        """
        Extract all href URLs from the current page.
        Primary: JS querySelectorAll (returns absolute URLs).
        Fallback: BeautifulSoup parse of page_source.
        """
        try:
            links = self.driver.execute_script(
                "return Array.from(document.querySelectorAll('a[href]')).map(a => a.href)"
            )
            if isinstance(links, list):
                return [l for l in links if isinstance(l, str) and l]
        except Exception as exc:
            logger.debug("JS link extraction failed: %s", exc)

        # Fallback: BeautifulSoup
        if _BS4_AVAILABLE:
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(self.driver.page_source, "lxml")
                base_url = self.get_current_url()
                from urllib.parse import urljoin
                hrefs = []
                for tag in soup.find_all("a", href=True):
                    hrefs.append(urljoin(base_url, tag["href"]))
                return hrefs
            except Exception as exc:
                logger.debug("BS4 link extraction failed: %s", exc)

        return []
