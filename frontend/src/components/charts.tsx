import { useEffect, useId, useMemo, useRef, useState } from "react";
import { formatWitaClock } from "../app/time";
import { formatAmount } from "../lib/format";

export type SeriesPoint = { at: string; equity: string; cash: string; exposure: string };

const num = (value: string) => Number(value);

export function compactIdr(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1e9) return `${(value / 1e9).toFixed(2).replace(".", ",")}B`;
  if (abs >= 1e6) return `${(value / 1e6).toFixed(2).replace(".", ",")}M`;
  if (abs >= 1e3) return `${(value / 1e3).toFixed(0)}K`;
  return value.toFixed(0);
}

/** Thin trend line for a metric. Decorative; the value it sits next to is the information. */
export function Sparkline({ values, label }: { values: number[]; label: string }) {
  if (values.length < 2) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const points = values
    .map((v, i) => `${((i / (values.length - 1)) * 76 + 2).toFixed(1)},${(22 - ((v - min) / span) * 18).toFixed(1)}`)
    .join(" ");
  return (
    <svg className="sparkline" viewBox="0 0 80 26" role="img" aria-label={label}>
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.25" strokeLinejoin="round" />
    </svg>
  );
}

const DEFAULT_W = 720;
const H = 230;
const PAD = { l: 62, r: 10, t: 10, b: 22 };
const DD_H = 46;

/** Width of the element in CSS pixels, so SVG text keeps its real size at any container width. */
export function useMeasuredWidth(): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(DEFAULT_W);
  useEffect(() => {
    const element = ref.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const update = () => setWidth(Math.max(320, Math.round(element.getBoundingClientRect().width)) || DEFAULT_W);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

/** Equity line with a running-peak drawdown strip. Values are tabular text in the tooltip. */
export function EquityChart({ points, now }: { points: SeriesPoint[]; now: Date }) {
  const [hover, setHover] = useState<number | null>(null);
  const [wrapRef, W] = useMeasuredWidth();
  const clipId = useId();
  const model = useMemo(() => {
    const t = points.map((p) => Date.parse(p.at));
    const v = points.map((p) => num(p.equity));
    const t0 = t[0];
    const t1 = t[t.length - 1] === t0 ? t0 + 1 : t[t.length - 1];
    let lo = Math.min(...v);
    let hi = Math.max(...v);
    const margin = (hi - lo || hi * 0.01 || 1) * 0.12;
    lo -= margin;
    hi += margin;
    const x = (time: number) => PAD.l + ((time - t0) / (t1 - t0)) * (W - PAD.l - PAD.r);
    const y = (value: number) => PAD.t + (1 - (value - lo) / (hi - lo)) * (H - PAD.t - PAD.b);
    let peak = -Infinity;
    const dd = v.map((value) => {
      peak = Math.max(peak, value);
      return peak > 0 ? (peak - value) / peak : 0;
    });
    const maxDd = Math.max(...dd, 0.01);
    return { t, v, x, y, dd, maxDd, lo, hi, t0, t1 };
  }, [points, W]);

  if (points.length < 2) {
    return (
      <p className="chart-empty" role="status">
        {points.length === 0 ? "No observations in this range yet." : "One observation so far; a line needs at least two."}
      </p>
    );
  }
  const line = model.v.map((value, i) => `${model.x(model.t[i]).toFixed(1)},${model.y(value).toFixed(1)}`).join(" ");
  const baseY = H - PAD.b;
  const area = `${model.x(model.t0).toFixed(1)},${baseY} ${line} ${model.x(model.t1).toFixed(1)},${baseY}`;
  const yTicks = [0, 1, 2, 3].map((i) => model.lo + ((model.hi - model.lo) * i) / 3);
  const xTicks = [0, 1, 2, 3, 4, 5].map((i) => model.t0 + ((model.t1 - model.t0) * i) / 5);
  const ddLine = model.dd
    .map((d, i) => `${model.x(model.t[i]).toFixed(1)},${(2 + (d / model.maxDd) * (DD_H - 6)).toFixed(1)}`)
    .join(" ");
  const active = hover === null ? null : points[hover];

  function onMove(event: React.PointerEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * W;
    const time = model.t0 + ((px - PAD.l) / (W - PAD.l - PAD.r)) * (model.t1 - model.t0);
    let best = 0;
    for (let i = 1; i < model.t.length; i++) if (Math.abs(model.t[i] - time) < Math.abs(model.t[best] - time)) best = i;
    setHover(best);
  }

  return (
    <div className="equity-chart" ref={wrapRef}>
      <svg
        width={W}
        height={H}
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Equity from ${compactIdr(model.v[0])} to ${compactIdr(model.v[model.v.length - 1])} over ${points.length} observations`}
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
      >
        <clipPath id={clipId}>
          <rect x={PAD.l} y={PAD.t} width={W - PAD.l - PAD.r} height={H - PAD.t - PAD.b} />
        </clipPath>
        {yTicks.map((tick) => (
          <g key={tick}>
            <line x1={PAD.l} x2={W - PAD.r} y1={model.y(tick)} y2={model.y(tick)} className="chart-grid" />
            <text x={PAD.l - 8} y={model.y(tick) + 3} textAnchor="end" className="chart-axis">
              {compactIdr(tick)}
            </text>
          </g>
        ))}
        {xTicks.map((tick, i) => (
          <text key={tick} x={model.x(tick)} y={H - 6} textAnchor={i === 0 ? "start" : i === xTicks.length - 1 ? "end" : "middle"} className="chart-axis">
            {formatWitaClock(new Date(tick)).slice(0, 5)}
          </text>
        ))}
        <g clipPath={`url(#${clipId})`}>
          <polygon points={area} className="chart-area" />
          <polyline points={line} className="chart-line" />
        </g>
        {active && hover !== null && (
          <g>
            <line x1={model.x(model.t[hover])} x2={model.x(model.t[hover])} y1={PAD.t} y2={baseY} className="chart-cursor" />
            <circle cx={model.x(model.t[hover])} cy={model.y(model.v[hover])} r="3" className="chart-dot" />
          </g>
        )}
      </svg>
      <svg width={W} height={DD_H} viewBox={`0 0 ${W} ${DD_H}`} className="drawdown-strip" role="img" aria-label={`Drawdown up to ${(model.maxDd * 100).toFixed(2)} percent below the running peak`}>
        <line x1={PAD.l} x2={W - PAD.r} y1="2" y2="2" className="chart-grid" />
        <polyline points={ddLine} className="chart-dd" />
        <text x={PAD.l - 8} y="8" textAnchor="end" className="chart-axis">0%</text>
        <text x={PAD.l - 8} y={DD_H - 4} textAnchor="end" className="chart-axis">-{(model.maxDd * 100).toFixed(1).replace(".", ",")}%</text>
      </svg>
      {active && (
        <dl className="chart-tooltip" aria-live="polite">
          <dt>{formatWitaClock(new Date(active.at))} WITA</dt>
          <dd />
          <dt>Equity</dt><dd>{formatAmount(Number(active.equity))}</dd>
          <dt>Cash</dt><dd>{formatAmount(Number(active.cash))}</dd>
          <dt>Exposure</dt><dd>{formatAmount(Number(active.exposure))}</dd>
          <dt>Drawdown</dt><dd>{(model.dd[hover ?? 0] * 100).toFixed(2).replace(".", ",")}%</dd>
        </dl>
      )}
      <span className="visually-hidden">Latest observation {formatWitaClock(now)}</span>
    </div>
  );
}

/** Usage bar: fill = used/limit, amber tick = warn threshold, end of track = hard limit. */
export function LimitBar({ utilization, warnAt, status }: { utilization: number | null; warnAt: number; status: string }) {
  const pct = utilization === null ? 0 : Math.min(utilization, 1) * 100;
  return (
    <span className={`limit-bar limit-bar--${status.toLowerCase()}`} role="img" aria-label={utilization === null ? "Utilization unavailable" : `${(utilization * 100).toFixed(0)} percent of limit used`}>
      <i style={{ width: `${pct}%` }} />
      <b style={{ left: `${warnAt * 100}%` }} />
    </span>
  );
}

/** Running drawdown with the warn (70%) and hard-limit lines drawn at their policy values. */
export function DrawdownChart({
  points,
  hardLimit,
  warnAt,
}: {
  points: SeriesPoint[];
  hardLimit: number | null;
  warnAt: number;
}) {
  const [wrapRef, W] = useMeasuredWidth();
  if (points.length < 2) {
    return <p className="chart-empty" role="status">Not enough observations to draw drawdown.</p>;
  }
  const t = points.map((p) => Date.parse(p.at));
  let peak = -Infinity;
  const dd = points.map((p) => {
    peak = Math.max(peak, Number(p.equity));
    return peak > 0 ? (peak - Number(p.equity)) / peak : 0;
  });
  const top = Math.max(hardLimit ?? 0, ...dd) * 1.15 || 0.05;
  const t0 = t[0];
  const t1 = t[t.length - 1] === t0 ? t0 + 1 : t[t.length - 1];
  const x = (time: number) => PAD.l + ((time - t0) / (t1 - t0)) * (W - PAD.l - PAD.r);
  const y = (value: number) => PAD.t + (value / top) * (H - PAD.t - PAD.b);
  const line = dd.map((d, i) => `${x(t[i]).toFixed(1)},${y(d).toFixed(1)}`).join(" ");
  const ticks = [0, 1, 2, 3].map((i) => (top * i) / 3);
  const xTicks = [0, 1, 2, 3, 4].map((i) => t0 + ((t1 - t0) * i) / 4);
  return (
    <div className="equity-chart" ref={wrapRef}>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Drawdown from 0 to ${(Math.max(...dd) * 100).toFixed(2)} percent`}>
        {ticks.map((tick) => (
          <g key={tick}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(tick)} y2={y(tick)} className="chart-grid" />
            <text x={PAD.l - 8} y={y(tick) + 3} textAnchor="end" className="chart-axis">{(tick * 100).toFixed(0)}%</text>
          </g>
        ))}
        {xTicks.map((tick, i) => (
          <text key={tick} x={x(tick)} y={H - 6} textAnchor={i === 0 ? "start" : i === xTicks.length - 1 ? "end" : "middle"} className="chart-axis">{formatWitaClock(new Date(tick)).slice(0, 5)}</text>
        ))}
        <polygon points={`${x(t0)},${y(0)} ${line} ${x(t1)},${y(0)}`} className="chart-area" />
        <polyline points={line} className="chart-line" />
        {hardLimit !== null && (
          <>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(hardLimit * warnAt)} y2={y(hardLimit * warnAt)} className="chart-warn" />
            <text x={W - PAD.r} y={y(hardLimit * warnAt) - 3} textAnchor="end" className="chart-axis chart-axis--warn">Warn {(hardLimit * warnAt * 100).toFixed(1).replace(".", ",")}%</text>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(hardLimit)} y2={y(hardLimit)} className="chart-hard" />
            <text x={W - PAD.r} y={y(hardLimit) - 3} textAnchor="end" className="chart-axis chart-axis--hard">Hard limit {(hardLimit * 100).toFixed(0)}%</text>
          </>
        )}
      </svg>
    </div>
  );
}
