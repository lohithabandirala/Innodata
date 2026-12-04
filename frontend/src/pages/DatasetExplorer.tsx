import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { qs } from "@/services/api";
import { Badge, Button, Card, Empty, Field, PageHeader, Select } from "@/components/ui";
import { DatasetPicker } from "@/components/DatasetPicker";
import { SampleInspector } from "@/components/SampleInspector";
import { ALL_CAPABILITIES, CHART_TYPES, DEFECTS, capLabel, human } from "@/lib/utils";

const PAGE = 36;

export default function DatasetExplorer() {
  const [ds, setDs] = useState("");
  const [f, setF] = useState<any>({ search: "", domain: "", chart_type: "", defect: "", capability: "", difficulty: "", split: "", defective: "", set_kind: "" });
  const [page, setPage] = useState(0);
  const [sel, setSel] = useState<string | null>(null);
  const meta = useApi<any>(ds ? `/api/datasets/${ds}` : null, [ds]);
  const path = ds ? `/api/datasets/${ds}/samples${qs({ ...f, limit: PAGE, offset: page * PAGE })}` : null;
  const samples = useApi<any>(path, [path]);
  useEffect(() => setPage(0), [ds, JSON.stringify(f)]);
  const set = (k: string, v: string) => setF((x: any) => ({ ...x, [k]: v }));
  const total = samples.data?.total ?? 0;

  return (
    <div>
      <PageHeader eyebrow="Dataset explorer" title="Browse images, questions and annotations">
        Filter by defect, question type, difficulty and split. Selecting an image shows its questions, overlays and evidence-visibility checks.
      </PageHeader>
      <Card bodyClass="p-3">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-5">
          <Field label="Dataset"><DatasetPicker value={ds} onChange={setDs} /></Field>
          <Field label="Board ID">
            <div className="relative"><Search className="absolute left-2 top-2 h-3.5 w-3.5 text-slate-400" />
              <input className="input pl-7" placeholder="PCB_000…" value={f.search} onChange={(e) => set("search", e.target.value)} /></div>
          </Field>
          <Field label="Domain"><Select value={f.domain} onChange={(v) => set("domain", v)} options={[{ value: "", label: "any" }, { value: "pcb", label: "PCB boards" }, { value: "chart", label: "Charts" }]} /></Field>
          <Field label="Chart type"><Select value={f.chart_type} onChange={(v) => set("chart_type", v)} options={[{ value: "", label: "any" }, ...CHART_TYPES.map((c) => ({ value: c, label: c }))]} /></Field>
          <Field label="Defect"><Select value={f.defect} onChange={(v) => set("defect", v)} options={[{ value: "", label: "any" }, ...DEFECTS.map((d) => ({ value: d, label: human(d) }))]} /></Field>
          <Field label="Question type"><Select value={f.capability} onChange={(v) => set("capability", v)} options={[{ value: "", label: "any" }, ...ALL_CAPABILITIES.map((c) => ({ value: c, label: capLabel(c) }))]} /></Field>
          <Field label="Image difficulty"><Select value={f.difficulty} onChange={(v) => set("difficulty", v)} options={["", "easy", "medium", "hard", "expert"].map((x) => ({ value: x, label: x || "any" }))} /></Field>
          <Field label="Split"><Select value={f.split} onChange={(v) => set("split", v)} options={["", "train", "validation", "test"].map((x) => ({ value: x, label: x || "any" }))} /></Field>
          <Field label="Board state"><Select value={f.defective} onChange={(v) => set("defective", v)} options={[{ value: "", label: "any" }, { value: "true", label: "defective" }, { value: "false", label: "control" }]} /></Field>
          <Field label="Set"><Select value={f.set_kind} onChange={(v) => set("set_kind", v)} options={["", "standard", "counterfactual", "robustness", "real_transfer"].map((x) => ({ value: x, label: x || "any" }))} /></Field>
        </div>
        {meta.data && (
          <div className="num mt-3 flex flex-wrap gap-x-4 text-[11px] text-slate-500">
            <span>dataset {meta.data.id}</span><span>version {meta.data.version}</span><span>generator {meta.data.generator_version}</span>
            <span>templates {meta.data.question_template_version}</span><span>resolution {meta.data.config?.resolution}²</span><span>{total} matching images</span>
          </div>
        )}
      </Card>

      <div className="mt-4 grid gap-4 xl:grid-cols-[360px_minmax(0,1fr)]">
        <Card title="Gallery" subtitle={`${total} images`} bodyClass="p-3">
          {!samples.data?.items?.length ? <Empty title="No images match these filters" /> : (
            <>
              <div className="grid grid-cols-3 gap-2">
                {samples.data.items.map((s: any) => (
                  <button key={s.id} onClick={() => setSel(s.id)} className={`group relative aspect-square overflow-hidden rounded-md border ${sel === s.id ? "border-signal ring-1 ring-signal" : "border-slate-200 dark:border-ink-700"}`}>
                    <img src={s.image_url} loading="lazy" className="h-full w-full object-cover transition group-hover:scale-105" />
                    <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent p-1 text-left">
                      <div className="num text-[9px] text-slate-100">{s.board_id}</div>
                      <div className="flex items-center gap-1 whitespace-nowrap text-[8px] text-slate-300">
                        <span className={`h-1.5 w-1.5 rounded-full ${s.domain === "chart" ? "bg-sky-400" : s.is_defective ? "bg-rosex" : "bg-signal"}`} />{s.domain === "chart" ? `${s.chart_type} · ` : ""}{s.question_count}q · {s.difficulty}
                      </div>
                    </div>
                  </button>
                ))}
              </div>
              <div className="mt-3 flex items-center justify-between text-xs text-slate-500">
                <Button size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>Prev</Button>
                <span className="num">{page + 1} / {Math.max(1, Math.ceil(total / PAGE))}</span>
                <Button size="sm" disabled={(page + 1) * PAGE >= total} onClick={() => setPage(page + 1)}>Next</Button>
              </div>
            </>
          )}
        </Card>
        <div>{sel ? <SampleInspector sampleId={sel} /> : <Card><Empty title="Select an image">Its questions, reference answers and annotation overlays appear here.</Empty></Card>}</div>
      </div>
      {meta.data?.stats?.rejections && (
        <Card className="mt-4" title="Question-candidate rejections" subtitle="Templates rejected when evidence was ambiguous, occluded or not uniquely derivable">
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(meta.data.stats.rejections).slice(0, 24).map(([k, v]: any) => <Badge key={k}><span className="num">{v}</span> {k}</Badge>)}
          </div>
        </Card>
      )}
    </div>
  );
}
