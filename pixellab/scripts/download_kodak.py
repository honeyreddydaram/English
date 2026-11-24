"""Download the Kodak Lossless True Color Image Suite (24 PNGs, 768x512) into data/kodak.

    python scripts/download_kodak.py
"""
import sys
import time
import urllib.request
from pathlib import Path

DEST = Path(__file__).resolve().parent.parent / "data" / "kodak"
MIRRORS = [
    "https://r0k.us/graphics/kodak/kodak/kodim{:02d}.png",
    "http://r0k.us/graphics/kodak/kodak/kodim{:02d}.png",
]


def fetch(n: int) -> bool:
    out = DEST / f"kodim{n:02d}.png"
    if out.exists() and out.stat().st_size > 10_000:
        return True
    for m in MIRRORS:
        url = m.format(n)
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    data = r.read()
                if data[:8] == b"\x89PNG\r\n\x1a\n":
                    out.write_bytes(data)
                    return True
            except Exception as e:  # noqa: BLE001
                print(f"    {url}: {e}")
                time.sleep(1 + attempt)
    return False


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    failed = []
    for n in range(1, 25):
        ok = fetch(n)
        print(f"kodim{n:02d}.png  {'ok' if ok else 'FAILED'}")
        if not ok:
            failed.append(n)
    if failed:
        print("\nSome images failed. Download them by hand from https://r0k.us/graphics/kodak/ "
              f"and save them in {DEST}")
        sys.exit(1)
    print(f"\nAll 24 Kodak images are in {DEST}")


if __name__ == "__main__":
    main()
