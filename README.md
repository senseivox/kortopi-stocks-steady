# Kortopi Stocks Steady

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/senseivox/kortopi-stocks-steady/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/senseivox/kortopi-stocks-steady/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

Bounty: [predicted-stocks-week-01](https://make.fun/bounty/predicted-stocks-week-01)

Strategi saham AS konservatif untuk balapan paper-trading predicted.gg yang
dinilai dengan MPPM gamma=10. Referral: https://make.fun/r/278yhctv

## Alasan kuantitatif

MPPM gamma=10 menghukum varians jauh lebih keras daripada return mentah:
dalam aproksimasi orde kedua skor berperilaku seperti mu - 5 sigma^2,
sehingga ukuran posisi optimal konseptual sekitar sepersepuluh Kelly penuh.
Entri ini baru mulai pada sesi NYSE terakhir dari lima split (split
sebelumnya flat), jadi tidak ada ruang mengejar ketertinggalan dengan
leverage; satu sesi buruk menghapus peluang zona hadiah. Strategi ini
karena itu mengutamakan return kecil yang stabil:

- Diversifikasi delapan saham mega-cap likuid lintas sektor (AAPL, MSFT,
  NVDA, AMZN, GOOGL, JPM, XOM, UNH), long-only, kelas equities saja.
- Gross exposure dibatasi 48% equity, target 6% equity per saham, satu
  order maks 24% equity.
- Entry bertahap dua tranche berbasis waktu (separuh target sampai
  15:00 UTC, lalu penuh) dan rebalance band 1,5% equity untuk menghindari
  churn; order pending dihitung sebagai exposure agar tick berulang
  sebelum open tidak menggandakan tranche.
- Daily loss brake pada -0,35% equity: flatten dan berhenti hari itu.
- Half-lock sekali per hari bila day PnL mencapai +0,30% equity: gross
  dikurangi separuh dan tetap separuh untuk mengunci split yang baik.
- Tidak ada buy baru mulai 45 menit sebelum flatten; flatten terjadwal
  mulai 20:30 UTC (30 menit sebelum tutup sesi 21:00 UTC dan jauh sebelum
  deadline 22:13 UTC), dengan buy pending dibatalkan lebih dulu.

Rencana fills: order tes kecil, entry 8 saham dalam 2 tranche (sampai
16 order), dan flatten 8 posisi memberi jauh di atas minimum 10 fills
tanpa churn, dengan seluruh order race bertag mf1.<commit8>.<n>,
time_in_force day, dan extended_hours false.

## Menjalankan

Runner live adalah `bot.py`, satu tick per panggilan, ditick berkala oleh
scheduler. Konfigurasi hanya lewat environment: `PREDICTED_API_KEY`,
`COMMIT8`, opsional `PREDICTED_HANDLE`, `BOT_STATE_DIR`, dan `DRY_RUN=1`
untuk mock tanpa jaringan. Entrypoint sandbox `main.py` menyalin
`PREDICTED.json` ke `/output/PREDICTED.json`.
