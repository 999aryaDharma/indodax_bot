# CR-20261005 — ASUS deploy flow via main + Tailscale Funnel access

Tanggal: 2026-10-05. Keputusan pemilik (J9/A3/J3-transport). Status: ACCEPTED
arah; implementasi di `dev`, tanpa push/merge (otorisasi push terpisah).

## 1. A3: alur deploy baru ke ASUS

- Menggantikan: `.github/workflows/deploy.yml` lama (GCP VM, `ibs.service`
  legacy, `requirements.txt`, `~/indodax_bot`).
- Pengganti (diimplementasikan sesi ini, di `dev`): `Deploy to ASUS` —
  trigger push ke `main` + `workflow_dispatch`, environment
  `asus-production`, SSH via tailnet (Tailscale GitHub Action, OAuth),
  `known_hosts` dari secret (StrictHostKeyChecking=yes; mode lama
  `no` dilarang), deploy Phase-1 read-only console dulu (bukan trading),
  health-check + perintah rollback terdokumentasi.
- TIDAK PERNAH men-deploy: bot legacy, unit trading, kredensial.
- Fail-closed: tanpa secrets (`TAILSCALE_OAUTH_*`, `ASUS_TAILSCALE_HOST`,
  `ASUS_DEPLOY_USER`, `ASUS_SSH_PRIVATE_KEY`, `ASUS_SSH_KNOWN_HOSTS`,
  `ASUS_DEPLOY_PATH`) job gagal sebelum menyentuh host.
- Sebelum deploy nyata pertama: (a) secrets + environment reviewer
  dikonfigurasi pemilik; (b) dry-run via `workflow_dispatch` dari `dev`;
  (c) SSH tailnet ke ASUS diverifikasi manual; (d) health-check hijau.

## 2. J3-transport: Tailscale Funnel (mengamandemen ADR-011-tailscale)

- Pemilik memilih Funnel untuk akses operator (bukan Serve loopback-only).
- Konsekuensi keamanan (dibaca pemilik): Funnel = ingress PUBLIK. Kepercayaan
  header identitas TIDAK BOLEH mengandalkan loopback; wajib ditegakkan di
  app (allow-list operator + verifikasi identitas Tailscale di tiap request)
  dan isolasi dari runtime Research dibuktikan ulang (K8 dibuka kembali
  sebagai verifikasi-Funnel, bukan verifikasi-Serve).
- Amendemen dicatat di ADR-011-tailscale; re-verifikasi K8 = prasyarat
  sebelum console publik via Funnel ( Fase 5 ).

## 3. Dampak

- Manifest: tidak ada sprint baru sesi ini; program runtime multi-pair
  (H2) dan Task 3.5 (J6) dijadwalkan berikutnya.
- `.github/workflows/deploy.yml` berubah total di `dev` (belum diuji
  terhadap host nyata; butuh dry-run dispatch).
