import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Download } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { download, qs } from "@/services/api";
import { Button, Card, Chip, Empty, Field, MockBadge, PageHeader, Table } from "@/components/ui";
import { DatasetPicker } from "@/components/DatasetPicker";
import { CapabilityRadar } from "@/charts";
import { CAP_LABEL, fmt, pct } from "@/lib/utils";

const COLS = ["object_recognition", "defect_detection", "counting", "localization", "orientation", "spatial_reasoning", "comparative_reasoning", "multi_step_reasoning"];

export default function Leaderboard() {
  const [ds, setDs] = useState("");
  const [mock, setMock] = useState(true);
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<{ k: string; d: 1 | -1 }>({ k: "overall_score", d: -1 });
  const [cmp, setCmp] = useState<string[]>([]);
  const lb = useApi<any>(`/api/analytics/leaderboard${qs({ dataset_id: ds, include_mock: mock })}`, [ds, mock]);
  const rows = useMemo(() => {
    const r = (lb.data?.rows || []).filter((x: any) => !q || `${x.provider} ${x.model}`.toLowerCase().includes(q.toLowerCase()));
    return [...r].sort((a: any, b: any) => ((a[sort.k] ?? -1) > (b[sort.k] ?? -1) ? 1 : -1) * sort.d);
  }, [lb.data, q, sort]);
  const key = (r: any) => `${r.model_config_id}@${r.dataset_id}`;
  const th = (k: string, label: string) => (
    <button className="flex items-center gap-0.5" onClick={() => setSort({ k, d: sort.k === k ? (-sort.d as 1 | -1) : -1 })}>
      {label}{sort.k === k && (sort.d === -1 ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />)}
    </button>
  );
  const compared = rows.filter((r: any) => cmp.includes(key(r)));
  return (
    <div>
      <PageHeader eyebrow="Leaderboard" title="Model comparison"
        actions={<Button onClick={() => download(`/api/analytics/leaderboard.csv${qs({ dataset_id: ds, include_mock: mock })}`, "boardsight_leaderboard.csv")}><Download className="h-4 w-4" />CSV</Button>}>
        Only models with completed evaluation results appear. Ranks are given to non-mock models only; scores are macro-averaged over capabilities using the configured policy weights.
      </PageHeader>
      <Card bodyClass="p-3">
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-full sm:w-72"><Field label="Dataset"><DatasetPicker allowAll value={ds} onChange={setDs} /></Field></div>
          <div className="w-60"><Field label="Filter provider / model"><input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. gemini" /></Field></div>
          <Chip active={mock} onClick={() => setMock(!mock)}>show mock baselines</Chip>
        </div>
      </Card>
      <Card className="mt-4" bodyClass="p-0">
        {!rows.length ? <div className="p-4"><Empty title="No evaluated models">Run an evaluation first — the leaderboard never shows models without real results.</Empty></div> : (
          <Table head={["", th("rank", "Rank"), "Provider", "Model", th("overall_score", "Overall"), th("chart_score", "Charts"), ...COLS.map((c) => th(c, CAP_LABEL[c])), th("robustness", "Robustness"), "n"]}>
            {rows.map((r: any) => (
              <tr key={key(r)} className="hover:bg-slate-50 dark:hover:bg-ink-850">
                <td className="px-3 py-2"><input type="checkbox" className="accent-teal-400" checked={cmp.includes(key(r))} onChange={() => setCmp(cmp.includes(key(r)) ? cmp.filter((x) => x !== key(r)) : [...cmp, key(r)])} /></td>
                <td className="num px-3 py-2 text-slate-500">{r.rank ?? "—"}</td>
                <td className="px-3 py-2 text-xs text-slate-500">{r.provider}</td>
                <td className="px-3 py-2"><div className="flex items-center gap-1.5 font-medium">{r.model}{r.is_mock && <MockBadge />}</div>
                  <div className="num text-[10px] text-slate-500">{r.dataset_id}</div></td>
                <td className="px-3 py-2"><div className="num text-base font-semibold text-teal-700 dark:text-signal">{fmt(r.overall_score)}</div>
                  {r.overall_ci95 && <div className="num text-[10px] text-slate-500">CI {r.overall_ci95[0]}–{r.overall_ci95[1]}</div>}</td>
                <td className="num px-3 py-2 text-xs">{fmt(r.chart_score)}</td>
                {COLS.map((c) => <td key={c} className="num px-3 py-2 text-xs">{pct(r[c], 0)}</td>)}
                <td className="num px-3 py-2 text-xs">{r.robustness != null ? pct(r.robustness, 0) : "—"}</td>
                <td className="num px-3 py-2 text-xs text-slate-500">{r.n_items}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      <Card className="mt-4" title="Compare selected models" subtitle="Tick rows above to overlay their capability profiles">
        {compared.length ? <CapabilityRadar models={compared.map((r: any) => ({ name: `${r.model}${r.is_mock ? " (mock)" : ""}`, scores: r }))} />
          : <Empty title="Select two or more models to compare" />}
      </Card>
      <p className="mt-3 text-[11px] text-slate-500">Robustness = mean accuracy retention across perturbation conditions relative to the original image. Synthetic results are not equivalent to industrial deployment performance.</p>
    </div>
  );
}
