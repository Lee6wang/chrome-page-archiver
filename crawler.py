"""
crawler.py - BFS crawl engine.
Coordinates link extraction, filtering, MHTML/PDF export, and asset download.
"""

import logging
import os
import queue
import threading
import time
import urllib.request
import urllib.error
from collections import deque
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlparse

from chrome_client import ChromeClient
from utils import (
    has_static_extension,
    make_unique_filename,
    normalize_url,
    same_host,
    sanitize_filename,
    write_manifest,
    write_manifest_csv,
)

logger = logging.getLogger(__name__)


@dataclass
class CrawlConfig:
    start_url: str
    output_dir: str
    max_depth: int = 2
    max_pages: int = 50
    wait_timeout: float = 15.0
    extra_wait: float = 1.5
    export_pdf: bool = False
    download_assets: bool = True


@dataclass
class PageResult:
    index: int
    url: str
    depth: int
    type: str = "page"           # "page" or "asset"
    title: str = ""
    mhtml_path: str = ""
    pdf_path: str = ""
    local_path: str = ""         # for asset type
    status: str = "pending"      # ok | timeout | error
    error: str = ""


class CrawlEngine:
    """
    BFS crawl engine.
    Must be run in a background thread; communicates via result_queue.

    Queue message types:
        ("log",        message: str)
        ("page_done",  result: PageResult)
        ("progress",   current: int, total_estimate: int)
        ("crawl_done", results: list[PageResult])
    """

    def __init__(
        self,
        client: ChromeClient,
        config: CrawlConfig,
        result_queue: queue.Queue,
        stop_event: threading.Event,
    ):
        self.client = client
        self.config = config
        self.result_queue = result_queue
        self.stop_event = stop_event

        # Create output subdirectories
        self._mhtml_dir = os.path.join(config.output_dir, "mhtml")
        self._pdf_dir = os.path.join(config.output_dir, "pdf")
        self._assets_dir = os.path.join(config.output_dir, "assets")
        os.makedirs(self._mhtml_dir, exist_ok=True)
        if config.export_pdf:
            os.makedirs(self._pdf_dir, exist_ok=True)
        if config.download_assets:
            os.makedirs(self._assets_dir, exist_ok=True)

        self._results: list[PageResult] = []

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def run(self) -> list[PageResult]:
        """
        Execute BFS crawl. Guaranteed to put ("crawl_done", results) on queue.
        """
        try:
            self._run_bfs()
        except Exception as exc:
            logger.exception("Unhandled error in CrawlEngine.run")
            self._log(f"[FATAL] Crawl engine crashed: {exc}")
        finally:
            self._write_manifests()
            self.result_queue.put(("crawl_done", self._results))
        return self._results

    # ------------------------------------------------------------------
    # BFS
    # ------------------------------------------------------------------

    def _run_bfs(self) -> None:
        config = self.config
        page_queue: deque[tuple[str, int]] = deque()
        asset_queue: deque[tuple[str, int]] = deque()
        visited: set[str] = set()

        page_queue.append((config.start_url, 0))
        visited.add(config.start_url)

        page_index = 0

        while (page_queue or asset_queue) and not self.stop_event.is_set():
            # --- Process page queue first ---
            if page_queue and page_index < config.max_pages:
                url, depth = page_queue.popleft()
                result = self._crawl_page(url, depth, page_index)
                self._results.append(result)
                self.result_queue.put(("page_done", result))
                self.result_queue.put(("progress", page_index + 1, config.max_pages))
                page_index += 1

                if result.status == "ok" and depth < config.max_depth:
                    for link, link_type in self._classify_links(url, result):
                        if link not in visited:
                            visited.add(link)
                            if link_type == "page":
                                page_queue.append((link, depth + 1))
                            elif link_type == "asset" and config.download_assets:
                                asset_queue.append((link, depth + 1))

            elif asset_queue:
                url, depth = asset_queue.popleft()
                result = self._download_asset(url, depth, len(self._results))
                self._results.append(result)
                self.result_queue.put(("page_done", result))

            else:
                break

            if page_index >= config.max_pages and not asset_queue:
                self._log(f"Reached max_pages limit ({config.max_pages}).")
                break

    # ------------------------------------------------------------------
    # Crawl one page
    # ------------------------------------------------------------------

    def _crawl_page(self, url: str, depth: int, index: int) -> PageResult:
        result = PageResult(index=index, url=url, depth=depth, type="page")
        self._log(f"[{index}] Navigating: {url}  (depth={depth})")
        try:
            self.client.navigate(
                url,
                wait_timeout=self.config.wait_timeout,
                extra_wait=self.config.extra_wait,
            )
            result.title = self.client.get_current_title()
            self._log(f"[{index}] Page loaded: {result.title!r}")

            # MHTML
            mhtml_data = self.client.capture_mhtml()
            result.mhtml_path = self._save_mhtml(mhtml_data, result.title, index)
            self._log(f"[{index}] Saved MHTML: {os.path.basename(result.mhtml_path)}")

            # PDF (optional)
            if self.config.export_pdf:
                pdf_bytes = self.client.capture_pdf()
                result.pdf_path = self._save_pdf(pdf_bytes, result.title, index)
                self._log(f"[{index}] Saved PDF: {os.path.basename(result.pdf_path)}")

            result.status = "ok"

        except Exception as exc:
            exc_type = type(exc).__name__
            result.status = "timeout" if "Timeout" in exc_type else "error"
            result.error = str(exc)
            self._log(f"[{index}] {result.status.upper()}: {exc}")

        return result

    # ------------------------------------------------------------------
    # Link classification
    # ------------------------------------------------------------------

    def _classify_links(
        self, current_url: str, result: PageResult
    ) -> list[tuple[str, str]]:
        """
        Extract and classify links on the current page.
        Returns list of (url, "page"|"asset").
        Only returns links that pass same-host and not-yet-visited checks.
        Called after a successful navigate, so the driver is on the right page.
        """
        try:
            raw_links = self.client.extract_links()
        except Exception as exc:
            self._log(f"Link extraction failed: {exc}")
            return []

        classified = []
        for href in raw_links:
            normalized = normalize_url(current_url, href)
            if normalized is None:
                continue
            if not same_host(current_url, normalized):
                continue
            if has_static_extension(normalized):
                classified.append((normalized, "asset"))
            else:
                classified.append((normalized, "page"))
        return classified

    # ------------------------------------------------------------------
    # Asset download
    # ------------------------------------------------------------------

    def _download_asset(self, url: str, depth: int, index: int) -> PageResult:
        result = PageResult(index=index, url=url, depth=depth, type="asset")
        self._log(f"[asset] Downloading: {url}")
        try:
            path_part = urlparse(url).path
            filename_raw = os.path.basename(path_part) or "asset"
            _, ext = os.path.splitext(filename_raw)
            stem = sanitize_filename(filename_raw[: -len(ext)] if ext else filename_raw, "")
            stem = stem.rstrip(".")
            if not stem:
                stem = "asset"
            dest = make_unique_filename(self._assets_dir, stem, ext)

            urllib.request.urlretrieve(url, dest)  # timeout via socket default
            result.local_path = dest
            result.status = "ok"
            self._log(f"[asset] Saved: {os.path.basename(dest)}")
        except Exception as exc:
            result.status = "error"
            result.error = str(exc)
            self._log(f"[asset] FAILED {url}: {exc}")
        return result

    # ------------------------------------------------------------------
    # File saving helpers
    # ------------------------------------------------------------------

    def _save_mhtml(self, data: str, title: str, index: int) -> str:
        stem = f"{index:04d}_{sanitize_filename(title, '')}"
        path = make_unique_filename(self._mhtml_dir, stem, ".mhtml")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(data)
        return path

    def _save_pdf(self, data: bytes, title: str, index: int) -> str:
        stem = f"{index:04d}_{sanitize_filename(title, '')}"
        path = make_unique_filename(self._pdf_dir, stem, ".pdf")
        with open(path, "wb") as f:
            f.write(data)
        return path

    # ------------------------------------------------------------------
    # Manifest writing
    # ------------------------------------------------------------------

    def _write_manifests(self) -> None:
        entries = []
        for r in self._results:
            if r.type == "asset":
                entries.append({
                    "index": r.index,
                    "type": "asset",
                    "url": r.url,
                    "depth": r.depth,
                    "local_path": r.local_path,
                    "status": r.status,
                    "error": r.error,
                })
            else:
                entries.append({
                    "index": r.index,
                    "type": "page",
                    "url": r.url,
                    "depth": r.depth,
                    "title": r.title,
                    "mhtml_path": r.mhtml_path,
                    "pdf_path": r.pdf_path,
                    "status": r.status,
                    "error": r.error,
                })

        json_path = os.path.join(self.config.output_dir, "manifest.json")
        csv_path = os.path.join(self.config.output_dir, "manifest.csv")
        try:
            write_manifest(json_path, entries)
            self._log(f"Manifest written: {json_path}")
        except Exception as exc:
            self._log(f"WARNING: Could not write manifest.json: {exc}")
        try:
            write_manifest_csv(csv_path, entries)
            self._log(f"CSV manifest written: {csv_path}")
        except Exception as exc:
            self._log(f"WARNING: Could not write manifest.csv: {exc}")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _log(self, message: str) -> None:
        logger.info(message)
        self.result_queue.put(("log", message))
