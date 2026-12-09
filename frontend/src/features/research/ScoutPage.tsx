import { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen, Warning } from "@phosphor-icons/react";
import { getResearchScout, type ScoutData, type ScoutProspect } from "../../api/research";
import { Button } from "../../components/Button";
import { Notice } from "../../components/Notice";
import { Panel } from "../../components/primitives";
import { percent, rupiah } from "./AgentStage";
import "./ScoutPage.css";

const ATTRIBUTES: [keyof ScoutProspect["attributes"], string, string][] = [
  ["momentum_30d", "Momentum 30d", "Seberapa kuat kenaikan harga 30 hari dibanding koin lain"],
  ["momentum_7d", "Momentum 7d", "Seberapa kuat kenaikan harga 7 hari dibanding koin lain"],
  ["volume_surge", "Volume surge", "Volume 7 hari terakhir dibanding biasanya: minat yang sedang naik"],
  ["trend", "Trend", "100 = harga di atas EMA20 di atas EMA50 (uptrend), 50 = di atas EMA50, 0 = downtrend"],
  ["liquidity", "Liquidity", "Seberapa besar volume harian dibanding koin lain: makin besar makin mudah buy/sell"],
];
const FLAGS: Record<string, [string, string]> = {
  PUMP: ["Pump?", "Ada lonjakan > 40% dalam sehari (14 hari terakhir) atau > 100% dalam seminggu: rawan pump & dump"],
  THIN_LIQUIDITY: ["Liquidity tipis", "Median volume < Rp 1 M per hari: spread lebar, order besar menggeser harga"],
  VOLATILE: ["Volatil", "ATR > 12% sehari: harga bisa naik-turun sangat jauh dalam sehari"],
  FAR_FROM_HIGH: ["Jauh dari high", "Harga > 60% di bawah high 90 hari: bisa rebound, bisa juga sedang ditinggal"],
  NEW_LISTING: ["Baru listing", "Riwayat < 120 hari: data masih sedikit"],
};
const EXCLUDED: Record<string, string> = {
  TOO_ILLIQUID: "terlalu sepi (median volume < Rp 250 jt/hari)",
  HISTORY_TOO_SHORT: "riwayat < 60 hari",
  SUSPENDED: "maintenance / suspended",
  PEGGED: "stablecoin atau token emas",
  MAJOR: "BTC/ETH/SOL (sudah di Tournament)",
  NOT_IDR: "bukan pair IDR",
  NO_VOLUME: "volume kosong",
};
const asOf = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", dateStyle: "medium", timeStyle: "short" });

/** A scout's sentence: what stands out, in the order a trader would read it. */
function verdict(p: ScoutProspect, btc: number | null): string {
  const m = p.metrics;
  const good: string[] = [];
  if (m.return_30d > 0) good.push(`naik ${percent(m.return_30d)} dalam 30 hari`);
  if (btc !== null && m.return_30d - btc > 0.1) good.push(`jauh lebih kuat dari BTC (${percent(m.return_30d - btc)} relative strength)`);
  if (m.volume_surge >= 1.5) good.push(`volume ${m.volume_surge.toLocaleString("id-ID", { maximumFractionDigits: 1 })}× dari biasanya`);
  if (m.trend === 2) good.push("uptrend (di atas EMA20 dan EMA50)");
  const lead = good.length ? `Menarik: ${good.join(", ")}.` : "Belum ada yang menonjol; masuk daftar karena lebih baik dari koin lain yang cukup likuid.";
  return m.trend === 0 ? `${lead} Masih downtrend, jadi tunggu konfirmasi.` : lead;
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
        {ATTRIBUTES.map(([key, label, hint]) => (
          <li key={key} title={hint}>
            <span>{label}</span>
            <span className="scout-meter" aria-hidden="true"><i style={{ transform: `scaleX(${(p.attributes[key] / 100).toFixed(3)})` }} /></span>
            <b>{Math.round(p.attributes[key])}</b>
          </li>
        ))}
      </ul>
      <dl className="scout-stats">
        <div><dt>Return 30d</dt><dd className={m.return_30d >= 0 ? "is-up" : "is-down"}>{percent(m.return_30d)}</dd></div>
        <div><dt>Return 7d</dt><dd className={m.return_7d >= 0 ? "is-up" : "is-down"}>{percent(m.return_7d)}</dd></div>
        <div><dt>vs BTC 30d</dt><dd>{btc === null ? "—" : percent(m.return_30d - btc)}</dd></div>
        <div><dt>Volume/hari</dt><dd>{rupiah(Number(m.median_volume_idr_30d))}</dd></div>
        <div><dt>ATR (volatilitas)</dt><dd>{percent(m.atr_pct, false)}</dd></div>
        <div><dt>Dari high 90d</dt><dd>{percent(m.from_high_90d)}</dd></div>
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

/** Scout: an altcoin watchlist ranked from closed daily bars. Research only: never a buy signal. */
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
          <p>Pencari bakat: setiap hari memeriksa semua altcoin di Indodax dan memberi rating seperti kartu pemain. Ini watchlist untuk dipelajari, bukan sinyal beli.</p>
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
            Watchlist, bukan sinyal beli. Altcoin di Indodax sering sepi, spread lebar, dan rawan pump & dump. Market cap belum diukur (belum ada sumber data yang disetujui), jadi daftar ini berisi altcoin di luar BTC/ETH/SOL, belum tentu small cap. Koin yang menarik harus lewat alur biasa dulu (data → backtest → candidate → shadow) sebelum ada agent yang memakainya.
          </Notice>
          <section className="scout-summary" aria-label="Ringkasan">
            <div><b>{u.pairs_listed}</b><span>pair dicek</span></div>
            <div><b>{u.evaluated}</b><span>cukup likuid untuk dinilai</span></div>
            <div><b>{u.excluded.TOO_ILLIQUID ?? 0}</b><span>terlalu sepi</span></div>
            <div><b>{report.btc_return_30d === null ? "—" : percent(report.btc_return_30d)}</b><span>BTC 30 hari (pembanding)</span></div>
            <div><b>{asOf.format(new Date(report.as_of))}</b><span>laporan terakhir · {report.runs} laporan</span></div>
          </section>
          {report.prospects.length === 0 ? (
            <Panel><p className="scout-empty">Tidak ada altcoin yang lolos syarat likuiditas hari ini.</p></Panel>
          ) : (
            <ol className="scout-grid" aria-label="Prospek">
              {report.prospects.map((p, i) => <ProspectCard key={p.pair} p={p} rank={i + 1} btc={report.btc_return_30d} />)}
            </ol>
          )}
          <Panel title="Cara scout menilai" meta={report.policy_version}>
            <div className="scout-method">
              <p>
                OVR (overall) = {ATTRIBUTES.map(([key, label]) => `${Math.round((report.weights[key] ?? 0) * 100)}% ${label}`).join(" + ")}.
                Tiap atribut 0–100 adalah ranking koin itu dibanding koin lain yang lolos (100 = terbaik). Hanya candle harian yang sudah close yang dihitung.
              </p>
              <p>Tidak dinilai: {Object.entries(u.excluded).map(([reason, count]) => `${count} ${EXCLUDED[reason] ?? reason}`).join(" · ")}{u.fetch_failed ? ` · ${u.fetch_failed} gagal diambil` : ""}.</p>
            </div>
          </Panel>
        </>
      )}
    </main>
  );
}
