import { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen, Warning } from "@phosphor-icons/react";
import { getResearchScout, type ScoutData, type ScoutProspect, type ScoutReport } from "../../api/research";
import { Button } from "../../components/Button";
import { Notice } from "../../components/Notice";
import { Panel } from "../../components/primitives";
import { percent, rupiah } from "./AgentStage";
import "./ScoutPage.css";

type AttributeKey = keyof ScoutProspect["attributes"];
const ATTRIBUTES: [AttributeKey, string, string][] = [
  ["size", "Size", "Makin kecil market cap makin tinggi: ruang naiknya lebih besar (dan risikonya juga)"],
  ["momentum", "Momentum", "Kenaikan harga 30 hari dan 7 hari dibanding small cap lain"],
  ["float", "Float", "Market cap ÷ FDV: 100 = hampir semua supply sudah beredar, tidak ada token unlock besar menunggu"],
  ["activity", "Activity", "Volume global ÷ market cap: < 1–2% per hari = pasar mati, 5–30% = sehat"],
  ["trend", "Trend", "100 = harga di atas EMA20 di atas EMA50 (uptrend), 50 = di atas EMA50, 0 = downtrend"],
];
const FLAGS: Record<string, [string, string]> = {
  PUMP: ["Pump?", "Ada lonjakan > 40% dalam sehari (14 hari terakhir) atau > 100% dalam seminggu: rawan pump & dump"],
  PUMP_UNKNOWN: ["Pump: tidak diketahui", "Ada hari yang hilang di data 7/14 hari terakhir, jadi cek pump tidak bisa dihitung (bukan berarti aman)"],
  THIN_LIQUIDITY: ["Liquidity tipis", "Median volume di Indodax < Rp 1 M per hari: spread lebar, order besar menggeser harga"],
  VOLATILE: ["Volatil", "ATR > 12% sehari: harga bisa naik-turun sangat jauh dalam sehari"],
  NEW_LISTING: ["Baru listing", "Riwayat di Indodax < 120 hari: data masih sedikit"],
  LOW_FLOAT: ["Low float", "Market cap < 50% FDV: lebih dari separuh supply belum beredar; token unlock bisa menekan harga"],
  DEEP_DRAWDOWN: ["−90% dari ATH", "Harga sudah turun > 90% dari all-time high: bisa recovery, bisa juga proyek yang ditinggal"],
};
const EXCLUDED: Record<string, string> = {
  TOO_ILLIQUID: "terlalu sepi di Indodax (median volume < Rp 250 jt/hari)",
  NOT_SMALL_CAP: "market cap > US$1 miliar (bukan small cap)",
  NO_MARKET_DATA: "tidak ada data market cap",
  HISTORY_TOO_SHORT: "riwayat < 60 hari",
  SUSPENDED: "maintenance / suspended",
  PEGGED: "stablecoin atau token emas",
  MAJOR: "BTC/ETH/SOL (sudah di Tournament)",
  NOT_IDR: "bukan pair IDR",
  NO_VOLUME: "volume kosong",
};
const SOURCES: [string, string, string][] = [
  ["Size & momentum", "Liu, Tsyvinski & Wu, Common Risk Factors in Cryptocurrency (NBER)", "https://www.nber.org/papers/w25882"],
  ["Float & token unlock", "CoinGecko, Low vs High Float Crypto", "https://www.coingecko.com/research/publications/low-vs-high-float-crypto"],
  ["Token unlock", "Keyrock, What 16,000+ Token Unlocks Teach Us", "https://keyrock.com/from-locked-to-liquidity-what-16000-token-unlocks-teach-us/"],
];
const asOf = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", dateStyle: "medium", timeStyle: "short" });
const usd = new Intl.NumberFormat("id-ID", { style: "currency", currency: "USD", notation: "compact", minimumFractionDigits: 0, maximumFractionDigits: 1 });
const dash = (value: number | null | undefined, show: (v: number) => string) => (value === null || value === undefined ? "—" : show(value));
const upDown = (value: number | null) => (value === null ? undefined : value >= 0 ? "is-up" : "is-down");

/** A scout's sentence: what stands out, in the order a trader would read it. */
function verdict(p: ScoutProspect, btc: number | null): string {
  const m = p.metrics;
  const good: string[] = [];
  if (m.market_cap_usd !== undefined) good.push(`market cap ${usd.format(m.market_cap_usd)}`);
  if (m.float_ratio !== null && m.float_ratio !== undefined && m.float_ratio >= 0.9) good.push("hampir semua supply sudah beredar");
  if (m.return_30d !== null && m.return_30d > 0) good.push(`naik ${percent(m.return_30d)} dalam 30 hari`);
  if (btc !== null && m.return_30d !== null && m.return_30d - btc > 0.1) good.push(`jauh lebih kuat dari BTC (${percent(m.return_30d - btc)} relative strength)`);
  if (m.trend === 2) good.push("uptrend (di atas EMA20 dan EMA50)");
  const lead = good.length ? `${good.join(", ")}.` : "Belum ada yang menonjol.";
  const text = lead.charAt(0).toUpperCase() + lead.slice(1);
  return m.trend === 0 ? `${text} Masih downtrend, jadi tunggu konfirmasi.` : text;
}

function ProspectCard({ p, rank, btc }: { p: ScoutProspect; rank: number; btc: number | null }) {
  const m = p.metrics;
  const tier = p.overall >= 75 ? "is-top" : p.overall >= 50 ? "is-mid" : "is-low";
  return (
    <li className={`scout-card ${tier}`} data-pair={p.pair}>
      <header>
        <span className="scout-rank">#{rank}</span>
        <div className="scout-name"><strong>{p.name}</strong><small>{p.pair}</small></div>
        <div className="scout-ovr" aria-label={`Rating ${p.overall} dari 100`}><b>{Math.round(p.overall)}</b><small>OVR</small></div>
      </header>
      <ul className="scout-attrs" aria-label="Atribut">
        {ATTRIBUTES.map(([key, label, hint]) => {
          const value = p.attributes[key];
          return (
            <li key={key} title={hint}>
              <span>{label}</span>
              <span className="scout-meter" aria-hidden="true"><i style={{ transform: `scaleX(${((value ?? 0) / 100).toFixed(3)})` }} /></span>
              <b>{value === null || value === undefined ? "—" : Math.round(value)}</b>
            </li>
          );
        })}
      </ul>
      <dl className="scout-stats">
        <div><dt>Market cap</dt><dd>{dash(m.market_cap_usd, (v) => usd.format(v))}</dd></div>
        <div><dt>Float (MC/FDV)</dt><dd>{dash(m.float_ratio, (v) => percent(v, false))}</dd></div>
        <div><dt>Vol/MCap 24j</dt><dd>{dash(m.volume_to_cap, (v) => percent(v, false))}</dd></div>
        <div><dt>Return 7d</dt><dd className={upDown(m.return_7d)}>{dash(m.return_7d, (v) => percent(v))}</dd></div>
        <div><dt>Return 30d</dt><dd className={upDown(m.return_30d)}>{dash(m.return_30d, (v) => percent(v))}</dd></div>
        <div><dt>vs BTC 30d</dt><dd>{btc === null || m.return_30d === null ? "—" : percent(m.return_30d - btc)}</dd></div>
        <div><dt>Dari ATH</dt><dd>{dash(m.from_ath, (v) => percent(v))}</dd></div>
        <div><dt>Volume Indodax/hari</dt><dd>{rupiah(Number(m.median_volume_idr_30d))}</dd></div>
        <div><dt>ATR (volatilitas)</dt><dd>{percent(m.atr_pct, false)}</dd></div>
      </dl>
      <p className="scout-verdict">{verdict(p, btc)}</p>
      {p.flags.length > 0 && (
        <ul className="scout-flags" aria-label="Risiko">
          {p.flags.map((flag) => (
            <li key={flag} title={FLAGS[flag]?.[1] ?? flag}><Warning size={13} weight="fill" /> {FLAGS[flag]?.[0] ?? flag}</li>
          ))}
        </ul>
      )}
    </li>
  );
}

/** Did yesterday's picks beat BTC since? The only honest test of a scout. */
function TrackRecord({ report }: { report: ScoutReport }) {
  const record = report.track_record;
  return (
    <Panel title="Track record scout" meta="10 pick teratas tiap laporan vs BTC">
      {!record || record.status === "UNAVAILABLE" ? (
        <p className="scout-empty">Belum ada pick yang berumur 7 hari. Setiap laporan menyimpan harga semua koin; setelah 7 hari, 10 pick teratasnya dinilai: naik berapa sejak dipilih, dibanding BTC di periode yang sama.</p>
      ) : (
        <section className="scout-summary scout-track" aria-label="Track record">
          <div><b>{record.picks}</b><span>pick dinilai ({record.reports} laporan)</span></div>
          <div><b>{percent(record.mean_return)}</b><span>rata-rata return pick</span></div>
          <div><b>{percent(record.mean_btc_return)}</b><span>BTC di periode yang sama</span></div>
          <div><b>{percent(record.beat_btc_rate, false)}</b><span>pick yang mengalahkan BTC</span></div>
          <div><b>{percent(record.best)} / {percent(record.worst)}</b><span>terbaik / terburuk{record.missing ? ` · ${record.missing} hilang (delisting/suspend)` : ""}</span></div>
        </section>
      )}
    </Panel>
  );
}

/** Scout: Indodax small caps ranked like a screener, then judged forward. Never a buy signal. */
export function ScoutPage({ onNavigate }: { onNavigate?: (path: string) => void }) {
  const [state, setState] = useState<{ data: ScoutData | null; error: string | null; loading: boolean }>({ data: null, error: null, loading: true });
  const generation = useRef(0);
  const load = useCallback(async (signal?: AbortSignal) => {
    const current = ++generation.current;
    setState((s) => ({ ...s, loading: true, error: null }));
    try {
      const data = await getResearchScout(signal);
      if (!signal?.aborted && current === generation.current) setState({ data, error: null, loading: false });
    } catch (caught) {
      if (!signal?.aborted && current === generation.current) setState({ data: null, error: caught instanceof Error ? caught.message : "Unexpected API error.", loading: false });
    }
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const report = state.data?.status === "AVAILABLE" ? state.data.data : null;
  const u = report?.universe;
  return (
    <main className="workspace research-workspace">
      <header className="page-heading">
        <div>
          <h1>Scout</h1>
          <p>Pencari bakat: setiap hari menyaring small cap di Indodax dengan cara screener crypto (size, momentum, float, volume, trend) dan memberi rating seperti kartu pemain. Watchlist untuk dipelajari, bukan sinyal beli.</p>
        </div>
        <div className="heading-actions">
          {onNavigate && <Button variant="secondary" size="sm" onClick={() => onNavigate("/research/glossary?q=scout")}><BookOpen size={15} /> Cara membaca</Button>}
          <Button variant="secondary" size="sm" onClick={() => void load()} disabled={state.loading}>Refresh</Button>
        </div>
      </header>
      {state.loading && !state.data && <Notice tone="info" role="status">Memuat laporan scout…</Notice>}
      {state.error && (
        <Notice tone="critical" role="alert"><strong>Laporan scout tidak bisa dimuat</strong><p>{state.error}</p><Button variant="secondary" onClick={() => void load()}>Coba lagi</Button></Notice>
      )}
      {state.data?.status === "UNAVAILABLE" && (
        <Notice tone="info" role="status">{state.data.reason === "SCOUT_NOT_RUN_YET" ? "Scout belum pernah jalan. Laporan pertama muncul setelah putaran pertama selesai (beberapa menit)." : state.data.reason.replaceAll("_", " ")}</Notice>
      )}
      {report && u && (
        <>
          <Notice tone="warn" role="note">
            Watchlist, bukan sinyal beli. Tidak ada screener yang bisa menemukan 100x; ini hanya mengurutkan di mana layak dilihat. Small cap di Indodax sering sepi, spread lebar, dan rawan pump & dump. Koin yang menarik harus lewat alur biasa dulu (data → backtest → candidate → shadow) sebelum ada agent yang memakainya.
          </Notice>
          <section className="scout-summary" aria-label="Ringkasan">
            <div><b>{u.pairs_listed}</b><span>pair dicek</span></div>
            <div><b>{u.evaluated}</b><span>small cap yang dinilai</span></div>
            <div><b>{u.excluded.TOO_ILLIQUID ?? 0}</b><span>terlalu sepi</span></div>
            <div><b>{report.btc_return_30d === null ? "—" : percent(report.btc_return_30d)}</b><span>BTC 30 hari (pembanding)</span></div>
            <div><b>{asOf.format(new Date(report.as_of))}</b><span>laporan terakhir · {report.runs} laporan</span></div>
          </section>
          {report.prospects.length === 0 ? (
            <Panel><p className="scout-empty">Tidak ada small cap yang lolos syarat hari ini.</p></Panel>
          ) : (
            <ol className="scout-grid" aria-label="Prospek">
              {report.prospects.map((p, i) => <ProspectCard key={p.pair} p={p} rank={i + 1} btc={report.btc_return_30d} />)}
            </ol>
          )}
          <TrackRecord report={report} />
          <Panel title="Cara scout menilai" meta={report.policy_version}>
            <div className="scout-method">
              <p>
                OVR (overall) = {ATTRIBUTES.map(([key, label]) => `${Math.round((report.weights[key] ?? 0) * 100)}% ${label}`).join(" + ")}.
                Size dan Momentum adalah ranking dibanding small cap lain (100 = terbaik); Float, Activity dan Trend nilai mutlak. Atribut tanpa data ditulis "—" dan tidak dihitung (bobotnya dibagi ke atribut lain), bukan dianggap nol. Hanya candle harian yang sudah close yang dihitung.
              </p>
              <p>Syarat masuk: market cap di bawah US$1 miliar, cukup likuid di Indodax, riwayat ≥ 60 hari.</p>
              <p>Tidak dinilai: {Object.entries(u.excluded).map(([reason, count]) => `${count} ${EXCLUDED[reason] ?? reason}`).join(" · ")}{u.fetch_failed ? ` · ${u.fetch_failed} gagal diambil` : ""}.</p>
              <p>Dasar metode: {SOURCES.map(([what, title, href], i) => <span key={href}>{i > 0 && " · "}{what}: <a href={href} target="_blank" rel="noreferrer">{title}</a></span>)}.</p>
              {report.sources?.market && <p>Data market cap, FDV dan ATH: <a href="https://www.coingecko.com" target="_blank" rel="noreferrer">CoinGecko</a>. Harga dan volume: Indodax.</p>}
            </div>
          </Panel>
        </>
      )}
    </main>
  );
}
