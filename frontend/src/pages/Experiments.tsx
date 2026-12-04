import { Link, useNavigate, useParams } from "react-router-dom";
import { Download, FileText } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { download } from "@/services/api";
import { Badge, Button, Card, Empty, MockBadge, PageHeader, Table } from "@/components/ui";
import { CAP_LABEL, fmtDate, human, pct , capLabel } from "@/lib/utils";

export default function Experiments() {
  const { runId } = useParams();
  const nav = useNavigate();
  const runs = useApi<any[]>("/api/evaluations");
  const id = runId || runs.data?.[0]?.id;
  const run = useApi<any>(id ? `/api/evaluations/${id}` : null, [id], 2000, (r) => r.status === "running" || r.status === "queued");
  const r = run.data;
  const ds = useApi<any>(r ? `/api/datasets/${r.dataset_id}` : null, [r?.dataset_id]);
  return (
    <div>
      <PageHeader eyebrow="Experiment records" title="Reproducible experiment details">Every run stores the dataset version, generator and template versions, model identifiers, provider settings and prompt hash.</PageHeader>
      <div className="grid gap-4 lg:grid-cols-[300px_1fr]">
        <Card title="Runs" bodyClass="p-0">
          {!runs.data?.length ? <div className="p-4"><Empty title="No runs" /></div> : (
            <div className="max-h-[70vh] divide-y divide-slate-100 overflow-y-auto dark:divide-ink-800">
              {runs.data.map((x) => (
                <button key={x.id} onClick={() => nav(`/experiments/${x.id}`)} className={`block w-full px-4 py-2.5 text-left hover:bg-slate-50 dark:hover:bg-ink-850 ${x.id === id ? "bg-signal/5" : ""}`}>
                  <div className="num text-xs font-medium">{x.id}</div>
                  <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-500"><Badge tone={x.status === "completed" ? "signal" : x.status === "failed" ? "rose" : "amber"}>{x.status}</Badge>
                    {x.is_mock && <MockBadge />}{fmtDate(x.created_at)}</div>
                </button>
              ))}
            </div>
          )}
        </Card>
        {!r ? <Card><Empty title="Select a run" /></Card> : (
          <div className="space-y-4">
            <Card title={<span className="num">{r.id}</span>} subtitle={`${r.status} · created ${fmtDate(r.created_at)} · completed ${fmtDate(r.completed_at)}`}
              actions={<>
                <Button size="sm" onClick={() => download(`/api/export/evaluation/${r.id}`, `${r.id}.zip`)}><Download className="h-3.5 w-3.5" />responses</Button>
                <Button size="sm" disabled={r.status !== "completed"} onClick={() => download(`/api/export/report/${r.id}`, `report_${r.id}.md`)}><FileText className="h-3.5 w-3.5" />report.md</Button>
                <Button size="sm" disabled={r.status !== "completed"} onClick={() => download(`/api/export/report/${r.id}?format=json`, `report_${r.id}.json`)}>report.json</Button>
              </>}>
              <div className="grid gap-x-8 gap-y-1 text-xs md:grid-cols-2">
                {[
                  ["Experiment ID", r.id], ["Dataset", `${ds.data?.name ?? ""} v${ds.data?.version ?? "?"} (${r.dataset_id})`],
                  ["Generator version", r.versions?.generator], ["Question-template version", r.versions?.question_templates],
                  ["Scoring policy", r.versions?.scoring_policy], ["System prompt sha256", r.versions?.system_prompt_sha256],
                  ["Models", r.model_ids.join(", ")], ["Questions × models × repeats", `${r.total}`],
                  ["Repeats", r.settings?.repeats], ["Capabilities", r.settings?.capabilities?.map((c: string) => capLabel(c)).join(", ") || "all"],
                  ["Splits", r.settings?.splits?.join(", ") || "all"], ["Sets", r.settings?.set_kinds?.join(", ") || "all"],
                  ["Processed / correct / incorrect / failed", `${r.processed} / ${r.correct} / ${r.incorrect} / ${r.failed}`],
                  ["Tokens in / out", `${r.input_tokens} / ${r.output_tokens}`], ["Estimated cost", r.estimated_cost_usd ? `$${r.estimated_cost_usd}` : "—"],
                  ["Duration", r.duration_s != null ? `${r.duration_s.toFixed(1)} s` : "—"],
                ].map(([k, v]) => (
                  <div key={k as string} className="flex justify-between gap-3 border-b border-slate-100 py-1 dark:border-ink-800"><span className="text-slate-500">{k}</span><span className="num text-right">{v ?? "—"}</span></div>
                ))}
              </div>
              {r.message && <div className="mt-2 text-xs text-rosex">{r.message}</div>}
            </Card>
            <Card title="Provider settings (logged per model)">
              <pre className="num max-h-56 overflow-auto rounded bg-slate-100 p-3 text-[11px] dark:bg-ink-850">{JSON.stringify(r.versions?.model_settings, null, 2)}</pre>
            </Card>
            <Card title="Results" bodyClass="p-0">
              {!r.scores?.length ? <div className="p-4"><Empty title={r.status === "completed" ? "No scores" : "Scores appear when the run completes"} /></div> : (
                <Table head={["Model", "Overall", "Raw acc.", ...Object.values(CAP_LABEL), "Invalid", "API fail", "Top failure"]}>
                  {r.scores.map((s: any) => {
                    const m = s.metrics;
                    const top = Object.entries(m.failures || {}).sort((a: any, b: any) => b[1] - a[1])[0];
                    return (
                      <tr key={s.model_config_id}>
                        <td className="px-3 py-2 text-xs">{r.models?.[s.model_config_id]?.display_name ?? s.model_config_id} {r.models?.[s.model_config_id]?.is_mock && <MockBadge />}</td>
                        <td className="num px-3 py-2 font-semibold text-teal-700 dark:text-signal">{m.overall_score ?? "—"}</td>
                        <td className="num px-3 py-2 text-xs">{pct(m.raw_accuracy)}</td>
                        {Object.keys(CAP_LABEL).map((c) => <td key={c} className="num px-3 py-2 text-xs">{pct(m.capabilities?.[c]?.score, 0)}</td>)}
                        <td className="num px-3 py-2 text-xs">{pct(m.invalid_rate)}</td><td className="num px-3 py-2 text-xs">{pct(m.api_failure_rate)}</td>
                        <td className="px-3 py-2 text-xs">{top ? `${human(top[0])} (${top[1]})` : "—"}</td>
                      </tr>
                    );
                  })}
                </Table>
              )}
            </Card>
            <p className="text-xs text-slate-500">See <Link className="text-teal-600 dark:text-signal" to="/analysis">Research Analysis</Link> for charts and the failure gallery.</p>
          </div>
        )}
      </div>
    </div>
  );
}
