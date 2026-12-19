# Runbook: pekerjaan berat dikerjakan di laptop (Lenovo), bukan di ASUS

Keputusan owner 2026-12-19: training, tuning, dan backtest berat dijalankan di laptop. ASUS hanya
menerima hasil jadi, lalu menjalankan agent shadow. Trader dan feed shadow tidak perlu dimatikan.

Diukur 2026-12-19 pada replay SOL/IDR 1h dua tahun, C02 + M01 (17.544 bar): laptop ±20 ms per bar,
ASUS ±55–80 ms per bar (konsol Research dibatasi 1 CPU). Satu sampel, bukan kualifikasi host.

## Kapan dipakai

| Pekerjaan | Tempat |
|---|---|
| Training / tuning ML dan DL | Laptop, selalu (lihat `model-promotion-lenovo-to-asus.md`) |
| Backtest 1h dua tahun, dua atau lebih | Laptop, alur di bawah |
| Satu backtest kecil dari halaman Experiments | ASUS boleh |
| Mendaftarkan candidate dan agent shadow | ASUS (agent hidup di sana) |

## Aturan

- Root Research di ASUS tetap satu-satunya sumber data. Salinan di laptop sekali pakai.
- Hasil hanya **ditambahkan** dengan `scripts/offload_backtests.py merge`. Jangan menimpa file
  `*.sqlite` di ASUS, dan jangan menyalin `agents/` ke arah mana pun.
- Jalankan dari **git worktree pada commit image konsol ASUS**. Folder hasil `git archive` di dalam
  repo salah: plan mencatat `git rev-parse HEAD`, jadi yang tertulis adalah commit repo induk.
- Tentukan pipeline yang dijalankan sebelum melihat hasil. Run yang gagal tetap dicatat.
- Saat menyalin, tidak boleh ada experiment yang masih `RUNNING` di ASUS.
- Laptop tidak boleh sleep. Empat replay bersamaan memakai sekitar 1 GB RAM.

## Alur

Ganti `TGL`, pipeline, dan id. `R` adalah root Research di ASUS (`INDODAX_RESEARCH_DIR` di
`deploy/phase1/.env`). Perintah di bawah memakai Git Bash, dari root repo.

### 1. Model baru (kalau perlu)

Latih di laptop, kemas, pasang di ASUS. Contoh 2026-12-19 untuk SOL:

```bash
python scripts/train_first_models.py --state-root .local-app/models-TGL --pairs sol_idr --dl
python scripts/package_models.py --state-root .local-app/models-TGL --out .local-app/kit-TGL/bundle \
    --models M01_sol_idr:1.0.0 M06_sol_idr:1.0.0 D03_sol_idr:1.0.0
```

Di ASUS, dengan konsol Research berhenti (satu penulis per store), panggil `install_model_package`
lalu `register_gated_pipelines` (`scripts/bootstrap_first_launch.py`) dari container sekali jalan yang
memakai image konsol, seperti pada langkah 5. Image tidak membawa kedua skrip itu, jadi mount dari
kit. Pipeline yang terbit: `pipe_<koin>_<strategi>_<model>`.

### 2. Siapkan kode dan salinan data di laptop

```bash
W=.local-app/offload-TGL; mkdir -p $W/root
SHA=$(ssh asus-server 'docker exec indodax-trading-research-console-1 printenv GIT_SHA')
git worktree add --detach $W/code $SHA
cp scripts/offload_backtests.py $W/code/scripts/      # bila commit itu belum punya skripnya
ssh asus-server "cd $R && tar -czf - --exclude=exp_queue.sqlite.artifacts .namespace datasets models \
    strategies.sqlite* pipelines.sqlite* candidates runtime_plans experiments/experiments.sqlite* \
    exp_queue.sqlite*" | tar -xzf - -C $W/root
```

Ukurannya sekitar 70 MB, 2–3 menit lewat Tailscale. Jangan membuat experiment di konsol selama
menyalin. `agents/`, `scout/`, dan hasil backtest lama tidak perlu disalin.

### 3. Jalankan di laptop

```bash
cd $W/code
python scripts/offload_backtests.py run --root ../root --workers 4 pipe_sol_c02_m06 pipe_sol_c07_m01
```

Tiap baris keluaran berisi pipeline, id experiment, dan durasi (2026-12-19: lima replay bersamaan
selesai dalam 13 menit). Menjalankan ulang aman: run yang sudah
`SUCCESS` dipakai lagi. Cek `git_sha` di `../root/runtime_plans/<pipeline>.json` sama dengan `$SHA`.

### 4. Kemas dan kirim

```bash
python scripts/offload_backtests.py pack --root ../root --out ../bundle exp_... exp_...
cd ../../..; S=/srv/storage/trading-bot/staging/offload-TGL
tar -czf - -C $W bundle -C $W/code scripts/offload_backtests.py | \
    ssh asus-server "mkdir -p $S/backup && tar -xzf - -C $S && chmod -R a+rX $S"
```

### 5. Tambahkan ke ASUS

Cadangkan dua database yang berubah, hentikan konsol Research beberapa detik, merge, nyalakan lagi.
`trap` menyalakan konsol juga saat merge gagal.

```bash
ssh asus-server "set -e
C=indodax-trading-research-console-1; IMG=\$(docker inspect -f '{{.Image}}' \$C)
docker stop -t 30 \$C >/dev/null; trap \"docker start \$C\" EXIT
cp $R/experiments/experiments.sqlite* $R/exp_queue.sqlite* $S/backup/ 2>/dev/null || true
test -s $S/backup/experiments.sqlite && test -s $S/backup/exp_queue.sqlite
docker run --rm --network none --user 10001:10001 --read-only --tmpfs /tmp --cap-drop ALL \
    -v $R:/research -v $S:/kit:ro -e PYTHONPATH=/app/src -w /app \$IMG \
    python /kit/scripts/offload_backtests.py merge --root /research --bundle /kit/bundle"
```

Merge memeriksa hash semua file dulu. Experiment, job, atau plan yang sudah ada dengan isi berbeda
menolak seluruh bundle sebelum ada yang ditulis (`EXPERIMENT_CONFLICT`, `JOB_CONFLICT`,
`PLAN_CONFLICT`). Bundle yang sama boleh di-merge dua kali.

### 6. Jadikan agent shadow

Dari konsol: **Candidates** → bekukan hasil → *Admit to shadow* → *Run as shadow agent*. Feed shadow
menerapkan permintaan pada siklus berikutnya dan memberi warmup 400 bar sendiri. Agent yang masuk
belakangan mendapat cohort baru (mis. `cohort-ml-sol_idr-20261219`), tidak ikut cohort lama.

Cek: agent `RUNNING`, tidak ada file di `agents/requests/failed/`, dan memori shadow masih di bawah
batasnya (`docker stats`; 2026-12-20: 31 agent memakai 2,1 dari 3 GiB).

### 7. Bersihkan

```bash
git worktree remove --force $W/code
rm -rf $W
```

Simpan `staging/offload-TGL/backup` di ASUS sampai agent baru terbukti berjalan.

## Kalau salah

- **Merge ditolak:** belum ada yang tertulis. Baca nama konfliknya; jangan hapus data ASUS.
- **Merge terputus di tengah:** jalankan lagi. Experiment yang sudah masuk dilewati. Bila muncul
  `EXPERIMENT_DIRECTORY_EXISTS`, folder sudah dipindah tetapi belum tercatat: pindahkan folder itu ke
  luar `experiments/`, lalu ulangi.
- **Batal seluruhnya:** hentikan konsol, kembalikan dua database dari `backup/`, nyalakan lagi. Hanya
  aman selama belum ada experiment lain yang dibuat dan belum ada candidate dari hasil itu.

## Batas yang diketahui

- Versi pustaka laptop dan ASUS tidak sama (2026-12-19: numpy 2.5/2.4, onnxruntime 1.20/1.32, xgboost
  2.0/3.2). Uji kesamaan 2026-12-19, C02 + M01 (XGBoost/ONNX tidak ikut diuji) dijalankan di kedua
  host: 957 order, kas akhir, posisi, dan semua putusan gate sama; selisih probabilitas maksimum 4e-16.
  Yang berbeda hanya id order dan jam eksekusi. Ulangi untuk jenis model lain atau bila pustaka berganti.
- Hasil backtest mentah **belum dipotong biaya** (tarif historisnya belum terverifikasi). Jangan membaca
  kas akhirnya sebagai untung.
- Skrip tidak memindahkan candidate, model, atau dataset. Itu lewat alurnya sendiri.
- Merge belum pernah direview pihak independen.
