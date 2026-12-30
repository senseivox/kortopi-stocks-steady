#!/usr/bin/env python3
"""Entrypoint sandbox make.fun: salin PREDICTED.json ke /output/PREDICTED.json."""
import os
import shutil


def main():
    src = None
    for candidate in ("/bot/PREDICTED.json", "PREDICTED.json",
                      os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json")):
        if os.path.exists(candidate):
            src = candidate
            break
    if src is None:
        raise SystemExit("PREDICTED.json tidak ditemukan")
    os.makedirs("/output", exist_ok=True)
    shutil.copyfile(src, "/output/PREDICTED.json")


if __name__ == "__main__":
    main()
