import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, PolarAngleAxis, PolarGrid, PolarRadiusAxis, Radar,
  RadarChart, ResponsiveContainer, Scatter, ComposedChart, Tooltip, XAxis, YAxis, ReferenceLine,
} from "recharts";
import { CAP_LABEL, PALETTE, human } from "@/lib/utils";

const axis = { stroke: "#64748b", fontSize: 11, tickLine: false };
const grid = <CartesianGrid strokeDasharray="2 4" stroke="#33415555" vertical={false} />;
const tip = {
  contentStyle: { background: "#0b0f15", border: "1px solid #2a3442", borderRadius: 8, fontSize: 12, color: "#e2e8f0" },
  itemStyle: { color: "#e2e8f0" },
  labelStyle: { color: "#94a3b8" },
  cursor: { fill: "#5eead410" },
};

export function DistributionBars({ data, height = 220, color = PALETTE[0], horizontal = false }: { data: Record<string, number>; height?: number; color?: string; horizontal?: boolean }) {
  const rows = Object.entries(data || {}).map(([k, v]) => ({ name: CAP_LABEL[k] || human(k), value: v })).sort((a, b) => b.value - a.value);
  if (horizontal)
    return (
      <ResponsiveContainer width="100%" height={Math.max(height, rows.length * 22 + 20)}>
        <BarChart data={rows} layout="vertical" margin={{ left: 10, right: 16 }}>
          <XAxis type="number" {...axis} allowDecimals={false} />
          <YAxis type="category" dataKey="name" {...axis} width={150} />
          <Tooltip {...tip} />
          <Bar dataKey="value" fill={color} radius={[0, 3, 3, 0]} barSize={12} />
        </BarChart>
      </ResponsiveContainer>
    );
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: -18 }}>
        {grid}
        <XAxis dataKey="name" {...axis} interval={0} angle={-25} textAnchor="end" height={60} />
        <YAxis {...axis} allowDecimals={false} />
        <Tooltip {...tip} />
        <Bar dataKey="value" fill={color} radius={[3, 3, 0, 0]} barSize={22} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Donut({ data, height = 220 }: { data: Record<string, number>; height?: number }) {
  const rows = Object.entries(data || {}).map(([k, v]) => ({ name: human(k), value: v }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <PieChart>
        <Pie data={rows} dataKey="value" nameKey="name" innerRadius="55%" outerRadius="80%" paddingAngle={2} stroke="none">
          {rows.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
        </Pie>
        <Tooltip {...tip} />
        <Legend iconSize={8} wrapperStyle={{ fontSize: 11, color: "#94a3b8" }} />
      </PieChart>
    </ResponsiveContainer>
  );
}

/** models: [{name, scores: {cap: 0..1}}] */
export function CapabilityBars({ models, height = 280, caps = Object.keys(CAP_LABEL), labels = CAP_LABEL }: { models: { name: string; scores: Record<string, number | null | undefined> }[]; height?: number; caps?: string[]; labels?: Record<string, string> }) {
  const rows = caps.map((c) => {
    const r: any = { cap: labels[c] ?? c };
    models.forEach((m) => (r[m.name] = m.scores[c] != null ? +((m.scores[c] as number) * 100).toFixed(1) : null));
    return r;
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: -18 }}>
        {grid}
        <XAxis dataKey="cap" {...axis} interval={0} angle={-20} textAnchor="end" height={55} />
        <YAxis {...axis} domain={[0, 100]} unit="%" />
        <Tooltip {...tip} />
        <Legend iconSize={8} wrapperStyle={{ fontSize: 11 }} />
        {models.map((m, i) => <Bar key={m.name} dataKey={m.name} fill={PALETTE[i % PALETTE.length]} radius={[2, 2, 0, 0]} />)}
      </BarChart>
    </ResponsiveContainer>
  );
}

export function CapabilityRadar({ models, height = 320, caps = Object.keys(CAP_LABEL), labels = CAP_LABEL }: { models: { name: string; scores: Record<string, number | null | undefined> }[]; height?: number; caps?: string[]; labels?: Record<string, string> }) {
  const rows = caps.map((c) => {
    const r: any = { cap: labels[c] ?? c };
    models.forEach((m) => (r[m.name] = m.scores[c] != null ? +((m.scores[c] as number) * 100).toFixed(1) : 0));
    return r;
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <RadarChart data={rows} outerRadius="72%">
        <PolarGrid stroke="#33415588" />
        <PolarAngleAxis dataKey="cap" tick={{ fill: "#94a3b8", fontSize: 11 }} />
        <PolarRadiusAxis domain={[0, 100]} tick={{ fill: "#64748b", fontSize: 9 }} axisLine={false} />
        {models.map((m, i) => (
          <Radar key={m.name} name={m.name} dataKey={m.name} stroke={PALETTE[i % PALETTE.length]} fill={PALETTE[i % PALETTE.length]} fillOpacity={0.12} strokeWidth={1.6} />
        ))}
        <Legend iconSize={8} wrapperStyle={{ fontSize: 11 }} />
        <Tooltip {...tip} />
      </RadarChart>
    </ResponsiveContainer>
  );
}

export function LeaderboardBars({ rows, height = 240 }: { rows: { name: string; score: number; mock?: boolean }[]; height?: number }) {
  return (
    <ResponsiveContainer width="100%" height={Math.max(height, rows.length * 34 + 30)}>
      <BarChart data={rows} layout="vertical" margin={{ left: 10, right: 30 }}>
        <XAxis type="number" domain={[0, 100]} {...axis} />
        <YAxis type="category" dataKey="name" {...axis} width={190} />
        <Tooltip {...tip} />
        <Bar dataKey="score" radius={[0, 3, 3, 0]} barSize={14} label={{ position: "right", fill: "#94a3b8", fontSize: 11 }}>
          {rows.map((r, i) => <Cell key={i} fill={r.mock ? "#fbbf2499" : PALETTE[0]} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

/** series: [{name, points: [{x, y}]}] */
export function MultiLine({ series, xKey = "x", height = 260, yUnit = "%", yDomain = [0, 100] as [number, number], ref100 }: {
  series: { name: string; points: { x: string; y: number | null }[] }[]; xKey?: string; height?: number; yUnit?: string; yDomain?: [number, number]; ref100?: boolean;
}) {
  const xs = Array.from(new Set(series.flatMap((s) => s.points.map((p) => p.x))));
  const rows = xs.map((x) => {
    const r: any = { [xKey]: x };
    series.forEach((s) => (r[s.name] = s.points.find((p) => p.x === x)?.y ?? null));
    return r;
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 0, left: -12 }}>
        {grid}
        <XAxis dataKey={xKey} {...axis} />
        <YAxis {...axis} domain={yDomain} unit={yUnit} />
        <Tooltip {...tip} />
        <Legend iconSize={8} wrapperStyle={{ fontSize: 11 }} />
        {ref100 && <ReferenceLine y={100} stroke="#64748b" strokeDasharray="3 3" />}
        {series.map((s, i) => <Line key={s.name} type="monotone" dataKey={s.name} stroke={PALETTE[i % PALETTE.length]} strokeWidth={2} dot={{ r: 3 }} connectNulls />)}
      </LineChart>
    </ResponsiveContainer>
  );
}

export function Histogram({ data, height = 220, color = PALETTE[1], xLabel }: { data: { bin: string; count: number }[]; height?: number; color?: string; xLabel?: string }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 8, left: -18 }}>
        {grid}
        <XAxis dataKey="bin" {...axis} label={xLabel ? { value: xLabel, position: "insideBottom", offset: -4, fill: "#64748b", fontSize: 10 } : undefined} />
        <YAxis {...axis} allowDecimals={false} />
        <Tooltip {...tip} />
        <Bar dataKey="count" fill={color} radius={[2, 2, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

/** bins: [{confidence, accuracy, count}] */
export function CalibrationChart({ series, height = 260 }: { series: { name: string; bins: { confidence: number; accuracy: number; count: number }[] }[]; height?: number }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart margin={{ top: 8, right: 16, bottom: 8, left: -12 }}>
        <CartesianGrid strokeDasharray="2 4" stroke="#33415555" />
        <XAxis type="number" dataKey="confidence" domain={[0, 1]} {...axis} label={{ value: "confidence", position: "insideBottom", offset: -4, fill: "#64748b", fontSize: 10 }} />
        <YAxis type="number" dataKey="accuracy" domain={[0, 1]} {...axis} />
        <Tooltip {...tip} />
        <Legend iconSize={8} wrapperStyle={{ fontSize: 11 }} />
        <Line data={[{ confidence: 0, accuracy: 0 }, { confidence: 1, accuracy: 1 }]} dataKey="accuracy" stroke="#64748b" strokeDasharray="4 4" dot={false} name="perfect calibration" legendType="none" />
        {series.map((s, i) => (
          <Scatter key={s.name} name={s.name} data={s.bins} fill={PALETTE[i % PALETTE.length]} line={{ stroke: PALETTE[i % PALETTE.length] }} />
        ))}
      </ComposedChart>
    </ResponsiveContainer>
  );
}

export function ConfusionMatrix({ cells }: { cells: { gold: string; pred: string; count: number }[] }) {
  if (!cells?.length) return <div className="text-xs text-slate-500">No defect-type questions answered.</div>;
  const golds = Array.from(new Set(cells.map((c) => c.gold))).sort();
  const preds = Array.from(new Set([...golds, ...cells.map((c) => c.pred)])).sort();
  const max = Math.max(...cells.map((c) => c.count));
  const get = (g: string, p: string) => cells.find((c) => c.gold === g && c.pred === p)?.count || 0;
  return (
    <div className="overflow-x-auto">
      <table className="text-[10px]">
        <thead>
          <tr>
            <th className="p-1 text-left text-slate-500">gold ↓ / pred →</th>
            {preds.map((p) => (
              <th key={p} className="w-7 p-0 pb-1 align-bottom"><div className="mx-auto whitespace-nowrap text-slate-400" style={{ writingMode: "vertical-rl", transform: "rotate(180deg)" }}>{human(p)}</div></th>
            ))}
          </tr>
        </thead>
        <tbody>
          {golds.map((g) => (
            <tr key={g}>
              <td className="whitespace-nowrap pr-2 text-slate-400">{human(g)}</td>
              {preds.map((p) => {
                const v = get(g, p);
                const diag = g === p;
                return (
                  <td key={p} className="h-7 w-7 border border-ink-800 text-center num" title={`${g} → ${p}: ${v}`}
                    style={{ background: v ? (diag ? `rgba(94,234,212,${0.15 + 0.75 * v / max})` : `rgba(251,113,133,${0.15 + 0.7 * v / max})`) : "transparent", color: v ? "#0b0f15" : "#475569" }}>
                    {v || ""}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
