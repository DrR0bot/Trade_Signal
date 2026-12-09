"""Download the SEC's quarterly insider-transaction data sets (every Form 3, 4 and 5).

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.sec_history --from 2012q1

Files are kept in data/raw/sec_insider and are not downloaded twice.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import zipfile
from pathlib import Path

import requests

from trade_signal.config import ROOT, load_settings

INDEX_URL = "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets"
RAW_DIR = ROOT / "data" / "raw" / "sec_insider"
_LINK = re.compile(r'href="([^"]*/(\d{4}q[1-4])_form345\.zip)"')


def quarter_links(page_html: str) -> dict[str, str]:
    """Quarter (such as '2024q3') -> download address, from the SEC's index page."""
    return {
        quarter: href if href.startswith("http") else "https://www.sec.gov" + href
        for href, quarter in _LINK.findall(page_html)
    }


def download(first_quarter: str, user_agent: str, folder: Path = RAW_DIR, pause: float = 0.5) -> list[Path]:
    """Fetch every quarter from first_quarter onwards that is not already on disk."""
    folder.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = user_agent
    page = session.get(INDEX_URL, timeout=60)
    page.raise_for_status()
    paths = []
    for quarter, url in sorted(quarter_links(page.text).items()):
        if quarter < first_quarter:
            continue
        path = folder / f"{quarter}.zip"
        paths.append(path)
        if path.exists():
            continue
        response = session.get(url, timeout=300)
        response.raise_for_status()
        partial = path.with_suffix(".part")
        partial.write_bytes(response.content)
        if not zipfile.is_zipfile(partial):
            partial.unlink()
            raise RuntimeError(f"{quarter}: the SEC did not return a zip file")
        partial.replace(path)
        print(f"{quarter}: {len(response.content) / 1e6:.1f} MB", flush=True)
        time.sleep(pause)
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="first", default="2012q1", help="first quarter, such as 2012q1")
    args = parser.parse_args(argv)
    settings = load_settings()
    problem = settings.sec_user_agent_problem()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    paths = download(args.first, settings.sec_user_agent)
    print(f"{len(paths)} quarters on disk, {paths[0].stem} to {paths[-1].stem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
