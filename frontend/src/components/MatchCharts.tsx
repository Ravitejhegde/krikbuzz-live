/**
 * Match charts in the Scorecard tab: the runs race (worm), runs per over (Manhattan)
 * and partnerships. Plain SVG drawn from the scorecard the server already sends, so
 * no chart library and no extra request. Every number is also in a table under
 * "Show the numbers", and the charts answer the keyboard as well as the pointer.
 */
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { columnPath, niceScale, ordinal, pointAt, teamHues, wormPoints, type Hue, type WormPoint } from "../charts";
import { surname } from "../format";
import { team } from "../teams";
import type { InningsCard } from "../types";

type Side = { inn: InningsCard; hue: Hue; points: WormPoint[] };
const MAX_OVERS = 20;
const hueVar = (h: Hue) => `var(--chart-${h})`;

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // Drawn at the measured width, however narrow; nothing is drawn until it is measured.
  return [ref, width] as const;
}

/** Arrow keys move the reading along the chart; Escape hides it. */
function useReader(count: number) {
  const [at, setAt] = useState<number | null>(null);
  const onKeyDown = (e: KeyboardEvent) => {
    const keys: Record<string, number> = { ArrowRight: 1, ArrowLeft: -1, Home: -Infinity, End: Infinity };
    if (e.key === "Escape") return setAt(null);
    if (!(e.key in keys)) return;
    e.preventDefault();
    const step = keys[e.key];
    const from = at ?? (step > 0 ? -1 : count);
    setAt(Math.max(0, Math.min(count - 1, Number.isFinite(step) ? from + step : step > 0 ? count - 1 : 0)));
  };
  return { at, setAt, onKeyDown };
}

function Legend({ sides }: { sides: Side[] }) {
  return (
    <ul className="chart-legend">
      {sides.map((s) => (
        <li key={s.inn.innings}>
          <span className="key-line" style={{ background: hueVar(s.hue) }} aria-hidden="true" />
          <span className="strong">{s.inn.battingTeam}</span>{" "}
          <span className="t-3 num">{s.inn.runs}/{s.inn.wickets} ({s.inn.overs})</span>
        </li>
      ))}
    </ul>
  );
}

function Tip({ x, width, title, rows }: { x: number; width: number; title: string;
  rows: { hue: Hue; value: string; label: string }[] }) {
  const w = 168;
  const left = Math.max(0, Math.min(width - w, x - w / 2));
  return (
    <div className="chart-tip" style={{ left, width: w }} aria-hidden="true">
      <div className="t-3">{title}</div>
      {rows.map((r) => (
        <div key={r.label} className="tip-row">
          <span className="key-line" style={{ background: hueVar(r.hue) }} />
          <strong className="num">{r.value}</strong> <span className="t-3">{r.label}</span>
        </div>
      ))}
    </div>
  );
}

function ChartCard({ title, note, children, table }: { title: string; note?: string; children: ReactNode;
  table: ReactNode }) {
  return (
    <section className="module chart-card" aria-label={title}>
      <div className="module-head"><h3 className="micro">{title}</h3>{note && <span className="micro">{note}</span>}</div>
      {children}
      <details className="chart-table">
        <summary>Show the numbers</summary>
        {table}
      </details>
    </section>
  );
}

// ---- the runs race: running total over by over, both innings on one axis ------------
function Worm({ sides }: { sides: Side[] }) {
  const [box, W] = useWidth();
  const H = 196;
  const m = { l: 34, r: 12, t: 12, b: 26 };
  const pw = W - m.l - m.r;
  const ph = H - m.t - m.b;
  const most = Math.max(10, ...sides.flatMap((s) => s.points.map((p) => p.runs)), sides[1]?.inn.target ?? 0);
  const { top, step } = niceScale(most);
  const x = (v: number) => m.l + (v / MAX_OVERS) * pw;
  const y = (v: number) => m.t + ph - (v / top) * ph;
  const stops = [...new Set(sides.flatMap((s) => s.points.map((p) => p.x)))].sort((a, b) => a - b);
  const { at, setAt, onKeyDown } = useReader(stops.length);
  const near = (e: PointerEvent) => {
    const rect = (e.currentTarget as SVGElement).getBoundingClientRect();
    const overs = ((e.clientX - rect.left - m.l) / pw) * MAX_OVERS;
    let best = 0;
    stops.forEach((s, i) => { if (Math.abs(s - overs) < Math.abs(stops[best] - overs)) best = i; });
    setAt(best);
  };
  const ticks = Array.from({ length: top / step + 1 }, (_, i) => i * step);
  const label = sides.map((s) => `${s.inn.battingTeam} ${s.inn.runs} for ${s.inn.wickets} after ${s.inn.overs} overs`).join("; ");
  const reading = at === null ? null : stops[at];
  if (!W) return <div className="chart" ref={box} style={{ height: H }} />;
  return (
    <div className="chart" ref={box}>
      <svg width={W} height={H} role="img" aria-label={`Runs race. ${label}. Arrow keys read it over by over.`} tabIndex={0}
        onPointerMove={near} onPointerDown={near} onPointerLeave={() => setAt(null)} onBlur={() => setAt(null)}
        onKeyDown={onKeyDown}>
        {ticks.map((t) => (
          <g key={t}>
            <line className="grid" x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} />
            <text className="axis" x={m.l - 6} y={y(t)} dy="0.32em" textAnchor="end">{t}</text>
          </g>
        ))}
        {[0, 5, 10, 15, 20].map((o) => (
          <text key={o} className="axis" x={x(o)} y={H - 8} textAnchor="middle">{o}</text>
        ))}
        {reading !== null && <line className="crosshair" x1={x(reading)} x2={x(reading)} y1={m.t} y2={m.t + ph} />}
        {sides.map((s) => (
          <g key={s.inn.innings} style={{ color: hueVar(s.hue) }}>
            <path className="worm" d={s.points.map((p, i) => `${i ? "L" : "M"}${x(p.x)},${y(p.runs)}`).join("")} />
            {s.points.map((p, i) => (i > 0 && p.wickets > s.points[i - 1].wickets ? (
              <circle key={p.x} className="dot" cx={x(p.x)} cy={y(p.runs)} r={4} />
            ) : null))}
            <circle className="dot" cx={x(s.points[s.points.length - 1].x)} cy={y(s.points[s.points.length - 1].runs)} r={4} />
          </g>
        ))}
      </svg>
      {reading !== null && (
        <Tip x={x(reading)} width={W}
          title={reading === 0 ? "Start" : `After ${sides.map((s) => pointAt(s.points, reading)?.label).find(Boolean)} overs`}
          rows={sides.flatMap((s) => {
            const p = pointAt(s.points, reading);
            return p ? [{ hue: s.hue, value: `${p.runs}/${p.wickets}`, label: s.inn.battingTeam }] : [];
          })} />
      )}
    </div>
  );
}

// ---- runs per over: one column per team per over, wickets as dots on top -----------
function Manhattan({ sides }: { sides: Side[] }) {
  const [box, W] = useWidth();
  const H = 176;
  const m = { l: 28, r: 8, t: 26, b: 26 };
  const pw = W - m.l - m.r;
  const ph = H - m.t - m.b;
  const most = Math.max(6, ...sides.flatMap((s) => s.inn.overList.map((o) => o.runs)));
  const { top, step } = niceScale(most);
  const slot = pw / MAX_OVERS;
  const bar = Math.max(3, Math.min(24, (slot - 4 - 2 * (sides.length - 1)) / sides.length));
  const groupW = bar * sides.length + 2 * (sides.length - 1);
  const y = (v: number) => m.t + ph - (v / top) * ph;
  const played = Math.max(...sides.map((s) => s.inn.overList.length), 1);
  const { at, setAt, onKeyDown } = useReader(played);
  const ticks = Array.from({ length: top / step + 1 }, (_, i) => i * step);
  const near = (e: PointerEvent) => {
    const rect = (e.currentTarget as SVGElement).getBoundingClientRect();
    setAt(Math.max(0, Math.min(played - 1, Math.floor((e.clientX - rect.left - m.l) / slot))));
  };
  const over = (s: Side, i: number) => s.inn.overList.find((o) => o.over === i);
  if (!W) return <div className="chart" ref={box} style={{ height: H }} />;
  return (
    <div className="chart" ref={box}>
      <svg width={W} height={H} role="img" tabIndex={0} onKeyDown={onKeyDown}
        aria-label={`Runs per over for ${sides.map((s) => s.inn.battingTeam).join(" and ")}. Arrow keys read it over by over.`}
        onPointerMove={near} onPointerDown={near} onPointerLeave={() => setAt(null)} onBlur={() => setAt(null)}>
        {ticks.map((t) => (
          <g key={t}>
            <line className="grid" x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} />
            <text className="axis" x={m.l - 6} y={y(t)} dy="0.32em" textAnchor="end">{t}</text>
          </g>
        ))}
        {[1, 5, 10, 15, 20].map((o) => (
          <text key={o} className="axis" x={m.l + (o - 0.5) * slot} y={H - 8} textAnchor="middle">{o}</text>
        ))}
        {at !== null && <rect className="hover-slot" x={m.l + at * slot} y={m.t - 18} width={slot} height={ph + 18} />}
        {Array.from({ length: played }, (_, i) => sides.map((s, k) => {
          const o = over(s, i);
          if (!o) return null;
          const x0 = m.l + i * slot + (slot - groupW) / 2 + k * (bar + 2);
          return (
            <g key={`${i}-${k}`} style={{ color: hueVar(s.hue) }}>
              <path className="col" d={columnPath(x0, bar, y(o.runs), y(0))} />
              {Array.from({ length: o.wickets }, (_, w) => (
                <circle key={w} className="dot" cx={x0 + bar / 2} cy={y(o.runs) - 7 - w * 10} r={4} />
              ))}
            </g>
          );
        }))}
      </svg>
      {at !== null && (
        <Tip x={m.l + (at + 0.5) * slot} width={W} title={`Over ${at + 1}`}
          rows={sides.flatMap((s) => {
            const o = over(s, at);
            if (!o) return [];
            const wk = o.wickets ? `, ${o.wickets} wkt${o.wickets > 1 ? "s" : ""}` : "";
            return [{ hue: s.hue, value: `${o.runs}`, label: `${s.inn.battingTeam}${wk}` }];
          })} />
      )}
    </div>
  );
}

function OversTable({ sides }: { sides: Side[] }) {
  const rows = Math.max(...sides.map((s) => s.inn.overList.length), 0);
  return (
    <table className="chart-numbers">
      <thead>
        <tr><th scope="col">Over</th>
          {sides.map((s) => <th key={s.inn.innings} scope="col" className="num">{team(s.inn.battingTeam).code} runs (total)</th>)}
        </tr>
      </thead>
      <tbody>
        {Array.from({ length: rows }, (_, i) => (
          <tr key={i}>
            <th scope="row">{i + 1}</th>
            {sides.map((s) => {
              const o = s.inn.overList.find((v) => v.over === i);
              const p = s.points[s.inn.overList.indexOf(o!) + 1];
              return <td key={s.inn.innings} className="num">{o && p ? `${o.runs}${o.wickets ? ` (${o.wickets}w)` : ""} · ${p.runs}/${p.wickets}` : "–"}</td>;
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The runs race and runs per over, for both innings of the match. */
export function MatchCharts({ innings }: { innings: InningsCard[] }) {
  if (!innings.length || !innings[0].overList.length) return null;
  const hues = teamHues(innings[0].battingTeam, innings[0].bowlingTeam);
  const sides: Side[] = innings.map((inn) => ({ inn, hue: hues[inn.battingTeam], points: wormPoints(inn) }));
  return (
    <>
      <ChartCard title="Runs race" note={sides[1]?.inn.target ? `Target ${sides[1].inn.target}` : undefined}
        table={<OversTable sides={sides} />}>
        <Legend sides={sides} />
        <Worm sides={sides} />
      </ChartCard>
      <ChartCard title="Runs per over" table={<OversTable sides={sides} />}>
        <Legend sides={sides} />
        <Manhattan sides={sides} />
      </ChartCard>
    </>
  );
}

/** Runs each pair added in one innings, wicket by wicket. */
export function Partnerships({ inn, all }: { inn: InningsCard; all: InningsCard[] }) {
  const stands = inn.partnerships ?? [];
  if (!stands.length) return null;
  const hues = teamHues(all[0].battingTeam, all[0].bowlingTeam);
  const most = Math.max(...stands.map((p) => p.runs), 1);
  return (
    <section className="module chart-card" aria-label={`${inn.battingTeam} partnerships`}>
      <div className="module-head"><h3 className="micro">Partnerships</h3><span className="micro">{inn.battingTeam}</span></div>
      <ol className="stands">
        {stands.map((p) => {
          const extras = p.runs - p.batters.reduce((n, b) => n + b.runs, 0);
          return (
            <li key={p.wicket} className="stand">
              <div className="stand-who">
                <span className="micro">{ordinal(p.wicket)} wkt</span>{" "}
                <span className="strong">{p.batters.map((b) => surname(b.name)).join(" & ")}</span>
                <span className="t-3 stand-split">
                  {p.batters.map((b) => `${surname(b.name)} ${b.runs} (${b.balls})`).join(" · ")}
                  {extras > 0 ? ` · extras ${extras}` : ""}
                </span>
              </div>
              <div className="stand-bar">
                <div className="stand-track">
                  <span className="stand-fill" style={{ width: `${(p.runs / most) * 100}%`, background: hueVar(hues[inn.battingTeam]) }} />
                  <span className="stand-runs num" style={{ left: `calc(${(p.runs / most) * 100}% + 6px)` }}>
                    {p.runs}{p.unbroken ? "*" : ""}
                    <span className="sr-only"> runs off {p.balls} balls{p.unbroken ? ", not out" : ""}</span>
                  </span>
                </div>
              </div>
            </li>
          );
        })}
      </ol>
      <p className="t-3 chart-foot">* not out. Balls faced are in brackets; extras count for the pair.</p>
    </section>
  );
}
