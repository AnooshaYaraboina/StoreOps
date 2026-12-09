"use client";
// Small dependency-free SVG line/area chart with a hover crosshair + tooltip.
// One series per chart (one y-axis); the card title names the series.
import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";

export interface LinePoint {
  x: string; // label (e.g. a day)
  y: number;
}

interface Props {
  points: LinePoint[];
  height?: number;
  format?: (v: number) => string;
  formatX?: (x: string) => string;
  label?: string;
  /** index from which points are highlighted (e.g. the "current period") */
  highlightFrom?: number;
}

function niceTicks(min: number, max: number, count = 4): number[] {
  if (max === min) return [min];
  const span = max - min;
  const step0 = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(step0)));
  const norm = step0 / mag;
  const step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
  const out: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(v);
  return out;
}

export default function LineChart({ points, height = 220, format = (v) => v.toLocaleString(), formatX = (x) => x, label = "Value", highlightFrom }: Props) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => setWidth(Math.max(260, entries[0].contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const m = { top: 12, right: 16, bottom: 26, left: 58 };
  const iw = width - m.left - m.right;
  const ih = height - m.top - m.bottom;

  const geo = useMemo(() => {
    if (!points.length) return null;
    const ys = points.map((p) => p.y);
    const lo = Math.min(0, ...ys);
    const hiRaw = Math.max(...ys);
    const ticks = niceTicks(lo, hiRaw * 1.05 || 1);
    const hi = Math.max(hiRaw, ticks[ticks.length - 1] ?? hiRaw) || 1;
    const sx = (i: number) => (points.length === 1 ? iw / 2 : (i / (points.length - 1)) * iw);
    const sy = (v: number) => ih - ((v - lo) / (hi - lo || 1)) * ih;
    const line = points.map((p, i) => `${i ? "L" : "M"}${sx(i).toFixed(1)},${sy(p.y).toFixed(1)}`).join("");
    const area = `${line}L${sx(points.length - 1).toFixed(1)},${ih}L0,${ih}Z`;
    const every = Math.max(1, Math.ceil(points.length / Math.max(2, Math.floor(iw / 90))));
    return { sx, sy, ticks, line, area, every };
  }, [points, iw, ih]);

  if (!points.length || !geo) return <div className="empty">No data</div>;

  const onMove = (e: MouseEvent<SVGRectElement>) => {
    const rect = (e.currentTarget as SVGRectElement).getBoundingClientRect();
    const x = e.clientX - rect.left;
    const i = Math.round((x / rect.width) * (points.length - 1));
    setHover(Math.max(0, Math.min(points.length - 1, i)));
  };

  const hp = hover != null ? points[hover] : null;
  const tipLeft = hover != null ? Math.min(Math.max(m.left + geo.sx(hover), 70), width - 70) : 0;

  return (
    <div className="chart" ref={wrap} style={{ height }}>
      <svg width={width} height={height} role="img" aria-label={`${label} over time`}>
        <g transform={`translate(${m.left},${m.top})`}>
          {geo.ticks.map((t) => (
            <g key={t}>
              <line x1={0} x2={iw} y1={geo.sy(t)} y2={geo.sy(t)} className="chart-grid" />
              <text x={-8} y={geo.sy(t)} dy="0.32em" textAnchor="end" className="chart-tick">
                {format(t)}
              </text>
            </g>
          ))}
          <line x1={0} x2={iw} y1={ih} y2={ih} className="chart-axis" />
          {highlightFrom != null && highlightFrom > 0 && highlightFrom < points.length && (
            <rect x={geo.sx(highlightFrom)} y={0} width={iw - geo.sx(highlightFrom)} height={ih} className="chart-band" />
          )}
          {points.map((p, i) =>
            i % geo.every === 0 ? (
              <text key={p.x} x={geo.sx(i)} y={ih + 17} textAnchor="middle" className="chart-tick">
                {formatX(p.x)}
              </text>
            ) : null,
          )}
          <path d={geo.area} className="chart-area" />
          <path d={geo.line} className="chart-line" />
          {hp && hover != null && (
            <g>
              <line x1={geo.sx(hover)} x2={geo.sx(hover)} y1={0} y2={ih} className="chart-cross" />
              <circle cx={geo.sx(hover)} cy={geo.sy(hp.y)} r={4.5} className="chart-dot" />
            </g>
          )}
          <rect x={0} y={0} width={iw} height={ih} fill="transparent" onMouseMove={onMove} onMouseLeave={() => setHover(null)} />
        </g>
      </svg>
      {hp && (
        <div className="chart-tip" style={{ left: tipLeft, top: 4 }}>
          <div className="chart-tip-x">{formatX(hp.x)}</div>
          <div>
            <span className="muted">{label}</span> <strong>{format(hp.y)}</strong>
          </div>
        </div>
      )}
    </div>
  );
}
