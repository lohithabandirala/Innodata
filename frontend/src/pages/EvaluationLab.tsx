import { useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, CircleSlash, Play, Plus, Square, XCircle } from "lucide-react";
import { api } from "@/services/api";
import { useApi } from "@/hooks/useApi";
import { Badge, Button, Card, Chip, Empty, ErrorNote, Field, MockBadge, PageHeader, Progress, Select, Stat } from "@/components/ui";
import { DatasetPicker } from "@/components/DatasetPicker";
import { CAPABILITIES, CAP_LABEL, fmtDate , ALL_CAPABILITIES, capLabel } from "@/lib/utils";

export default function EvaluationLab() {
  const [ds, setDs] = useState("");
  const models = useApi<any[]>("/api/models");
  const providers = useApi<any[]>("/api/providers/status");
  const runs = useApi<any[]>("/api/evaluations", [], 1500, (d) => d.some((r) => r.status === "running" || r.status === "queued"));
  const [sel, setSel] = useState<string[]>([]);
  const [caps, setCaps] = useState<string[]>([...ALL_CAPABILITIES]);
  const [splits, setSplits] = useState<string[]>([]);
  const [kinds, setKinds] = useState<string[]>([]);
  const [repeats, setRepeats] = useState(1);
  const [conc, setConc] = useState(4);
  const [maxQ, setMaxQ] = useState<string>("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [nm, setNm] = useState({ provider: "openai", model_id: "", display_name: "", base_url: "", api_key_env: "" });

  const toggle = (arr: string[], set: (a: string[]) => void, v: string) => set(arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);
  const run = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api.post("/api/evaluations/run", {
        dataset_id: ds, model_ids: sel, capabilities: caps.length === ALL_CAPABILITIES.length ? null : caps, splits: splits.length ? splits : null,
        set_kinds: kinds.length ? kinds : null, repeats, concurrency: conc, max_questions: maxQ ? +maxQ : null,
      });
      if (!r.created) setErr(`An identical run already exists (${r.id}); showing it below. Change settings to start a new one.`);
      runs.reload();
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const addModel = async () => {
    setErr(null);
    try {
      await api.post("/api/models/configure", { ...nm, base_url: nm.base_url || null, api_key_env: nm.api_key_env || null, display_name: nm.display_name || null });
      models.reload(); providers.reload(); setShowAdd(false);
    } catch (e: any) { setErr(e.message); }
  };
  const active = runs.data?.filter((r) => r.status === "running" || r.status === "queued") || [];
  const latest = runs.data?.[0];

  return (
    <div>
      <PageHeader eyebrow="Module 8 · evaluation engine" title="Model Evaluation Lab">
        Each model receives only the image and the question text, at temperature 0 where supported. Responses are parsed, normalised and scored against the protected reference answers.
      </PageHeader>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Run configuration" className="lg:col-span-2">
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Dataset"><DatasetPicker value={ds} onChange={setDs} /></Field>
            <div className="grid grid-cols-3 gap-2">
              <Field label="Repeats"><input className="input num" type="number" min={1} max={10} value={repeats} onChange={(e) => setRepeats(+e.target.value)} /></Field>
              <Field label="Concurrency"><input className="input num" type="number" min={1} max={16} value={conc} onChange={(e) => setConc(+e.target.value)} /></Field>
              <Field label="Max questions"><input className="input num" placeholder="all" value={maxQ} onChange={(e) => setMaxQ(e.target.value.replace(/\D/g, ""))} /></Field>
            </div>
          </div>
          <div className="mt-4">
            <div className="label mb-1.5 flex items-center justify-between"><span>Models</span>
              <button className="flex items-center gap-1 text-teal-600 dark:text-signal" onClick={() => setShowAdd(!showAdd)}><Plus className="h-3 w-3" />register model</button></div>
            {showAdd && (
              <div className="mb-3 grid grid-cols-2 gap-2 rounded-lg border border-dashed border-slate-300 p-3 dark:border-ink-600 md:grid-cols-6">
                <Select value={nm.provider} onChange={(v) => setNm({ ...nm, provider: v })} options={["openai", "gemini", "anthropic", "openrouter", "openai_compatible"].map((x) => ({ value: x, label: x }))} />
                <input className="input" placeholder="model id (e.g. gpt-4.1)" value={nm.model_id} onChange={(e) => setNm({ ...nm, model_id: e.target.value })} />
                <input className="input" placeholder="display name" value={nm.display_name} onChange={(e) => setNm({ ...nm, display_name: e.target.value })} />
                <input className="input" placeholder="base URL (compatible only)" value={nm.base_url} onChange={(e) => setNm({ ...nm, base_url: e.target.value })} />
                <input className="input" placeholder="key env var (optional)" value={nm.api_key_env} onChange={(e) => setNm({ ...nm, api_key_env: e.target.value.toUpperCase() })} />
                <Button variant="primary" onClick={addModel} disabled={!nm.model_id}>Save</Button>
                <div className="col-span-full text-[11px] text-slate-500">API keys are never entered here — set them as backend environment variables (see .env.example).</div>
              </div>
            )}
            <div className="grid gap-1.5 md:grid-cols-2">
              {models.data?.map((m) => (
                <label key={m.id} className={`flex cursor-pointer items-center justify-between rounded-md border px-3 py-2 text-sm transition ${sel.includes(m.id) ? "border-signal/60 bg-signal/5" : "border-slate-200 dark:border-ink-700"} ${!m.ready ? "opacity-55" : ""}`}>
                  <span className="flex items-center gap-2">
                    <input type="checkbox" disabled={!m.ready} checked={sel.includes(m.id)} onChange={() => toggle(sel, setSel, m.id)} className="accent-teal-400" />
                    <span>{m.display_name}</span>{m.is_mock && <MockBadge />}
                  </span>
                  <span className="flex items-center gap-1 text-[11px] text-slate-500">
                    <span className="num">{m.provider}</span>
                    {m.ready ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> : <span title={`set ${m.api_key_env}`}><CircleSlash className="h-3.5 w-3.5 text-slate-500" /></span>}
                  </span>
                </label>
              ))}
            </div>
          </div>
          <div className="mt-4 grid gap-3 md:grid-cols-3">
            <div className="md:col-span-3">
              <div className="label mb-1">Question categories</div>
              <div className="flex flex-wrap gap-1">{ALL_CAPABILITIES.map((c) => <Chip key={c} active={caps.includes(c)} onClick={() => toggle(caps, setCaps, c)}>{capLabel(c)}</Chip>)}</div>
            </div>
            <div><div className="label mb-1">Splits (none = all)</div><div className="flex flex-wrap gap-1">{["train", "validation", "test"].map((s) => <Chip key={s} active={splits.includes(s)} onClick={() => toggle(splits, setSplits, s)}>{s}</Chip>)}</div></div>
            <div className="md:col-span-2"><div className="label mb-1">Question sets (none = all)</div><div className="flex flex-wrap gap-1">{["standard", "counterfactual", "robustness", "real_transfer"].map((s) => <Chip key={s} active={kinds.includes(s)} onClick={() => toggle(kinds, setKinds, s)}>{s}</Chip>)}</div></div>
          </div>
          <div className="mt-4 space-y-2">
            <ErrorNote error={err} />
            <Button variant="primary" onClick={run} loading={busy} disabled={!ds || !sel.length || !caps.length}><Play className="h-4 w-4" /> Run evaluation</Button>
          </div>
        </Card>
        <Card title="Provider status" subtitle="Keys are read on the backend only">
          <div className="space-y-2">
            {providers.data?.map((p) => (
              <div key={p.provider} className="flex items-center justify-between text-sm">
                <span className="flex items-center gap-2">{p.configured ? <CheckCircle2 className="h-4 w-4 text-emerald-400" /> : <XCircle className="h-4 w-4 text-slate-500" />}
                  {p.provider} {p.is_mock && <MockBadge />}</span>
                <span className="num text-[11px] text-slate-500">{p.is_mock ? "demo mode" : p.configured ? "configured" : p.key_env}</span>
              </div>
            ))}
          </div>
          <p className="mt-4 text-[11px] leading-relaxed text-slate-500">Mock baselines (random / constant answers) never see the image or the gold answer. They give chance-level reference points and are never ranked as frontier-model results.</p>
        </Card>
      </div>

      <h2 className="mb-2 mt-6 text-sm font-semibold">Live status</h2>
      {latest ? (
        <div className="grid gap-3 md:grid-cols-4 lg:grid-cols-7">
          <Stat label="Processed" value={`${latest.processed}/${latest.total}`} />
          <Stat label="Correct" value={latest.correct} />
          <Stat label="Incorrect" value={latest.incorrect} />
          <Stat label="Failed API calls" value={latest.failed} />
          <Stat label="Duration" value={latest.duration_s != null ? `${latest.duration_s.toFixed(1)}s` : latest.status} />
          <Stat label="Tokens in/out" value={<span className="text-lg">{latest.input_tokens.toLocaleString()} / {latest.output_tokens.toLocaleString()}</span>} />
          <Stat label="Est. cost" value={latest.estimated_cost_usd ? `$${latest.estimated_cost_usd.toFixed(3)}` : "—"} hint="needs pricing in models.yaml" />
        </div>
      ) : null}
      <Card className="mt-3" bodyClass="p-0">
        {!runs.data?.length ? <div className="p-4"><Empty title="No evaluation runs yet" /></div> : (
          <div className="divide-y divide-slate-100 dark:divide-ink-800">
            {runs.data.slice(0, 12).map((r) => (
              <div key={r.id} className="px-4 py-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                  <div className="flex items-center gap-2">
                    <Link to={`/experiments/${r.id}`} className="num font-medium text-teal-700 hover:underline dark:text-signal">{r.id}</Link>
                    {r.is_mock && <MockBadge />}<span className="text-xs text-slate-500">{r.model_ids.join(", ")}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="num text-xs text-slate-500">{fmtDate(r.created_at)}</span>
                    <Badge tone={r.status === "completed" ? "signal" : r.status === "failed" ? "rose" : r.status === "cancelled" ? "slate" : "amber"}>{r.status}</Badge>
                    {(r.status === "running" || r.status === "queued") && <Button size="sm" variant="danger" onClick={() => api.post(`/api/evaluations/${r.id}/cancel`).then(() => runs.reload())}><Square className="h-3 w-3" />stop</Button>}
                  </div>
                </div>
                {(r.status === "running" || r.status === "queued") && <Progress className="mt-2" value={r.total ? r.processed / r.total : 0} />}
                <div className="num mt-1 flex gap-4 text-[11px] text-slate-500">
                  <span>{r.processed}/{r.total} processed</span><span className="text-emerald-500">{r.correct} correct</span><span>{r.incorrect} incorrect</span><span className="text-rosex">{r.failed} failed</span>
                  {r.message && <span className="text-rosex">{r.message}</span>}
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
      {active.length > 0 && <p className="mt-2 text-xs text-slate-500">{active.length} run(s) in progress · updating every 1.5 s</p>}
    </div>
  );
}
