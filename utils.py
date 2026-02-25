"""
utils.py - Utility functions for the Chrome archiving tool.
No internal project dependencies.
"""

import csv
import json
import os
import re
import tempfile
from urllib.parse import urljoin, urlparse, urlunparse


STATIC_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico",
    ".zip", ".rar", ".7z", ".exe", ".dmg", ".msi",
    ".mp4", ".mp3", ".avi", ".mov", ".wav", ".flac",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
}


def sanitize_filename(title: str, extension: str = ".mhtml") -> str:
    """Remove characters illegal in Windows filenames and truncate to 120 chars."""
    sanitized = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", title).strip()
    if not sanitized:
        sanitized = "untitled"
    # Reserve room for extension
    max_stem = 120 - len(extension)
    sanitized = sanitized[:max_stem]
    return sanitized + extension


def make_unique_filename(directory: str, base: str, ext: str) -> str:
    """
    Return a path in `directory` that does not yet exist.
    Tries base+ext first, then base(1)+ext, base(2)+ext, ...
    """
    candidate = os.path.join(directory, base + ext)
    if not os.path.exists(candidate):
        return candidate
    counter = 1
    while True:
        candidate = os.path.join(directory, f"{base}({counter}){ext}")
        if not os.path.exists(candidate):
            return candidate
        counter += 1


def normalize_url(base: str, href: str) -> str | None:
    """
    Resolve href relative to base, strip fragment, and validate scheme.
    Returns None if the URL should be skipped.
    """
    try:
        absolute = urljoin(base, href)
        parsed = urlparse(absolute)
        if parsed.scheme not in ("http", "https"):
            return None
        # Strip fragment
        clean = urlunparse((
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            parsed.query,
            "",  # no fragment
        ))
        return clean
    except Exception:
        return None


def same_host(url_a: str, url_b: str) -> bool:
    """Return True if both URLs have the same netloc (case-insensitive)."""
    try:
        return urlparse(url_a).netloc.lower() == urlparse(url_b).netloc.lower()
    except Exception:
        return False


def has_static_extension(url: str, extra_skip: set | None = None) -> bool:
    """
    Return True if the URL path ends with a known static file extension.
    Optionally extend with extra_skip set.
    """
    skip = STATIC_EXTENSIONS
    if extra_skip:
        skip = skip | extra_skip
    try:
        path = urlparse(url).path.lower()
        _, ext = os.path.splitext(path)
        return ext in skip
    except Exception:
        return False


def write_manifest(path: str, entries: list[dict]) -> None:
    """Atomically write entries as JSON to path."""
    dir_name = os.path.dirname(path) or "."
    try:
        fd, tmp_path = tempfile.mkstemp(dir=dir_name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(entries, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
    except Exception:
        raise


def write_manifest_csv(path: str, entries: list[dict]) -> None:
    """Atomically write entries as CSV to path."""
    if not entries:
        return
    dir_name = os.path.dirname(path) or "."
    fieldnames = list(entries[0].keys())
    # Ensure all keys are covered
    all_keys: set[str] = set()
    for e in entries:
        all_keys.update(e.keys())
    fieldnames = sorted(all_keys)

    try:
        fd, tmp_path = tempfile.mkstemp(dir=dir_name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(entries)
            os.replace(tmp_path, path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
    except Exception:
        raise
