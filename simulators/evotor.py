"""Доставка учебного чека в API склада."""

import argparse
import os
from pathlib import Path

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument(
        "--api", default=os.environ.get("WAREHOUSE_API_URL", "http://127.0.0.1:8000")
    )
    args = parser.parse_args()
    key = os.environ.get("EVOTOR_API_KEY")
    if not key:
        parser.error("Требуется EVOTOR_API_KEY.")
    try:
        response = httpx.post(
            args.api.rstrip("/") + "/api/v1/integrations/evotor/checks",
            headers={"X-Evotor-Key": key, "Content-Type": "application/json"},
            content=args.file.read_bytes(),
            timeout=10,
        )
        print(response.text)
        response.raise_for_status()
    except (OSError, httpx.HTTPError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
