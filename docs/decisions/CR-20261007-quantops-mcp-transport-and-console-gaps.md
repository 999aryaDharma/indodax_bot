# CR-20261007 — Transport MCP QuantOps dan disposisi celah console (K3/K5/K6)

Tanggal: 2026-10-07. Status: **DRAFT, menunggu keputusan pemilik**. Proses repo mewajibkan CR → dampak → ADR → spec/manifest → validasi → implementasi untuk kapabilitas material baru; dokumen ini adalah CR-nya. Tidak ada kode transport yang ditulis.

## 1. K6 — Transport untuk QuantOps MCP

**Kondisi sekarang.** `src/indodax_lab/mcp/` berisi dispatcher Python murni: `read_tools` (allowlist baca), `mutation_tools` (mutasi draft yang diaudit; aksi promosi terkuat = `request_promotion`) dan `server` (dispatcher tanpa transport, tanpa kredensial, audit ter-redaksi). Tool tak dikenal termasuk `submit_real_order`, `withdraw`, `direct_promote_live` ditolak. Tidak ada proses yang bisa dipanggil klien MCP.

**Usulan.**
- Transport **stdio** saja: satu proses `python -m indodax_lab.mcp.stdio_server`, JSON-RPC 2.0 baris-per-baris, dimulai oleh klien lokal. Tanpa socket, tanpa HTTP, tanpa listener jaringan.
- Hanya memetakan `tools/list` dan `tools/call` ke dispatcher yang sudah ada; tidak menambah tool baru dan tidak melonggarkan allowlist.
- Berjalan di proses Research, memakai namespace dan state Research; **tidak pernah** dikomposisikan dari `runtimes/production`. Tes arsitektur yang sudah ada (tidak ada jalur impor ke kapabilitas tulis Production) diperluas ke modul transport.
- Setiap panggilan tetap menulis audit; permintaan tanpa `request_id` ditolak; ukuran pesan dibatasi (usulan 256 KiB) dan konkurensi 1.

**Di luar cakupan (tetap dilarang).** HTTP/SSE/WebSocket transport, autentikasi jarak jauh, akses dari browser, tool order/withdraw/bypass, kredensial Production.

**Dampak.** Menambah satu modul (~150 baris) dan tes kontrak; tidak mengubah kontrak dispatcher. Risiko utama: klien MCP menjalankan mutasi draft. Mitigasi: mutasi sudah diaudit, hanya draft, dan promosi hanya berupa permintaan yang diekspor, tidak pernah diaktifkan.

**Keputusan yang diminta dari pemilik.**
1. Setujui transport stdio lokal di atas (ya / tidak / ubah).
2. Apakah mutasi draft ikut diekspos lewat transport atau hanya tool baca pada tahap pertama (rekomendasi: baca saja dulu).

## 2. K5 — Event stream Production dan kualifikasi lintas-konteks

`API-05`/`UI-07` (event stream) dan `API-06`/`UI-08` (kualifikasi browser lintas-konteks) bukan celah kode: keduanya sprint yang belum **diadmisi** ke manifest, dan AGENTS.md mewajibkan satu sprint READY dengan satu pemilik dan satu reviewer independen. Console sekarang memakai polling dengan freshness eksplisit, yang cukup untuk Phase 1 read-only. Rekomendasi: jangan bangun sebelum L3 (kontrol berpenjaga) ada, karena stream baru bernilai saat ada proses Production yang menulis state.

## 3. K3 — Backend Settings: disposisi per butir

| Butir | Disposisi | Alasan |
|---|---|---|
| Email | **Ditolak** (J6-9) | Kanal notifikasi adalah bot Telegram approvals; email tidak ditawarkan |
| Feed alert in-app | Sudah dilayani | Daftar insiden/eskalasi dibaca dari `IncidentStore` lewat router insiden; feed terpisah akan menduplikasi sumber yang sama |
| Editor kebijakan eskalasi | **Ditolak** | Nilai kebijakan berversi dan hanya berubah lewat amandemen (J6-RESOLUTIONS); editor UI akan melewati proses itu |
| API key / faktor keamanan / sesi | **Di luar desain** | Kunci view-only hanya lewat env root-only di host; identitas operator berasal dari allow-list Tailscale, bukan layanan identitas aplikasi |

Bila pemilik ingin salah satu dari butir yang ditolak, itu keputusan baru yang perlu CR sendiri.
