#!/usr/bin/env python3
"""Entrypoint sandbox make.fun untuk Kortopi Stocks Steady.

Tugasnya sengaja sempit dan jujur: menyalin PREDICTED.json (bind agent
predicted.gg) ke /output/PREDICTED.json agar pemeriksa kit make.fun bisa
membacanya. File ini tidak melakukan trading, tidak memanggil jaringan,
dan tidak membaca kredensial apa pun; runner live ada di bot.py dan
dijalankan terpisah di luar sandbox.

Urutan pencarian sumber dipertahankan persis: /bot/PREDICTED.json (layout
sandbox), lalu PREDICTED.json di direktori kerja, lalu di samping file ini.
"""
import os
import shutil
import sys


def find_predicted_json():
    """Kembalikan path PREDICTED.json pertama yang ada, atau None."""
    candidates = (
        "/bot/PREDICTED.json",
        "PREDICTED.json",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json"),
    )
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def main():
    src = find_predicted_json()
    if src is None:
        # Pesan menyebut semua lokasi yang dicoba agar kegagalan di sandbox
        # mudah didiagnosis tanpa menebak-nebak layout.
        raise SystemExit(
            "PREDICTED.json tidak ditemukan (dicoba: /bot/PREDICTED.json, "
            "./PREDICTED.json, dan di samping main.py)"
        )
    try:
        os.makedirs("/output", exist_ok=True)
        shutil.copyfile(src, "/output/PREDICTED.json")
    except OSError as exc:
        # Gagal salin (mis. /output tidak bisa ditulis) dilaporkan apa adanya
        # dengan kode keluar nonzero, bukan ditelan diam-diam.
        print(f"gagal menyalin {src} ke /output/PREDICTED.json: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
