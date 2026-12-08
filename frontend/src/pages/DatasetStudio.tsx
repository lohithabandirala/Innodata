import { useEffect, useState } from "react";
import { Play, Trash2 } from "lucide-react";
import { api } from "@/services/api";
import { useApi } from "@/hooks/useApi";
import { Badge, Button, Card, Chip, Empty, ErrorNote, Field, PageHeader, Progress, Select } from "@/components/ui";
import { SampleInspector } from "@/components/SampleInspector";
import { CHART_TYPES, DEFECTS, PHYSICAL, fmtDate, human } from "@/lib/utils";

export default function DatasetStudio() {
  const defaults = useApi<any>("/api/generation/defaults");
  const [cfg, setCfg] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const list = useApi<any[]>("/api/datasets", [], 1500, (d) => d.some((x) => x.status === "running" || x.status === "pending"));
  const [selected, setSelected] = useState<string | null>(null);
  const selectedStatus = list.data?.find((d) => d.id === selected)?.status;
  // Refetch samples when the selected dataset finishes generating (otherwise images only appear after a remount / tab switch).
  const samples = useApi<any>(selected && selectedStatus === "completed" ? `/api/datasets/${selected}/samples?limit=24` : null, [selected, selectedStatus]);
  const [sampleId, setSampleId] = useState<string | null>(null);

  useEffect(() => { if (defaults.data && !cfg) setCfg(defaults.data.config); }, [defaults.data]);
  useEffect(() => { if (!selected && list.data?.length) setSelected(list.data.find((d) => d.status === "completed")?.id || null); }, [list.data]);
  useEffect(() => { setSampleId(samples.data?.items?.[0]?.id || null); }, [samples.data]);

  const set = (k: string, v: any) => setCfg((c: any) => ({ ...c, [k]: v }));
  const start = async () => {
    setBusy(true); setErr(null);
    try {
      const d = await api.post("/api/datasets/generate", cfg);
      setSelected(null);
      list.reload();
      setTimeout(() => setSelected(d.id), 50);
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const diff = cfg?.difficulty_distribution || {};
  const renderers = defaults.data?.renderers || {};
  const current = list.data?.find((d) => d.id === selected);

  return (
    <div>
      <PageHeader eyebrow="Module A–C · synthetic generation" title="Synthetic Dataset Studio">
        Configure the procedural PCB generator, inject controlled defects, and render images with masks and annotations. Every image is reproducible from its seed.
      </PageHeader>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Generation configuration" className="lg:col-span-1">
          {!cfg ? <div className="text-xs text-slate-500">loading…</div> : (
            <div className="space-y-3">
              <Field label="Image domain" hint="PCB boards, charts (bar / line / pie), or both">
                <Select value={cfg.domain || "pcb"} onChange={(v) => set("domain", v)} options={[{ value: "pcb", label: "PCB boards" }, { value: "chart", label: "Charts" }, { value: "both", label: "PCB + charts" }]} />
              </Field>
              {cfg.domain !== "pcb" && cfg.chart && (
                <div className="space-y-2 rounded-md border border-slate-200 p-3 dark:border-ink-700">
                  <div className="label">Chart family</div>
                  <div className="grid grid-cols-2 gap-3">
                    {cfg.domain === "both" && <Field label="Charts"><input className="input num" type="number" min={1} value={cfg.chart.image_count} onChange={(e) => set("chart", { ...cfg.chart, image_count: +e.target.value })} /></Field>}
                    <Field label="Robustness sets" hint="×5 variants"><input className="input num" type="number" min={0} value={cfg.chart.robustness_sets} onChange={(e) => set("chart", { ...cfg.chart, robustness_sets: +e.target.value })} /></Field>
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {CHART_TYPES.map((t) => (
                      <Chip key={t} active={cfg.chart.chart_types.includes(t)} onClick={() => set("chart", { ...cfg.chart, chart_types: cfg.chart.chart_types.includes(t) ? cfg.chart.chart_types.filter((x: string) => x !== t) : [...cfg.chart.chart_types, t] })}>{t}</Chip>
                    ))}
                  </div>
                </div>
              )}
              <div className="grid grid-cols-2 gap-3">
                <Field label="Name"><input className="input" value={cfg.name} onChange={(e) => set("name", e.target.value)} /></Field>
                <Field label="Random seed"><input className="input num" type="number" value={cfg.seed} onChange={(e) => set("seed", +e.target.value)} /></Field>
                <Field label={cfg.domain === "chart" ? "Charts" : "Images (boards)"}><input className="input num" type="number" min={1} value={cfg.image_count} onChange={(e) => set("image_count", +e.target.value)} /></Field>
                <Field label="Questions / image"><input className="input num" type="number" min={1} max={20} value={cfg.questions_per_image} onChange={(e) => set("questions_per_image", +e.target.value)} /></Field>
                <Field label="Component density">
                  <Select value={cfg.component_density} onChange={(v) => set("component_density", v)} options={["auto", "low", "medium", "high"].map((x) => ({ value: x, label: x }))} />
                </Field>
                <Field label="Renderer">
                  <Select value={cfg.renderer} onChange={(v) => set("renderer", v)} options={Object.entries(renderers).map(([k, v]: any) => ({ value: k, label: `${k}${v.available ? "" : " (unavailable)"}` }))} />
                </Field>
                <Field label="Resolution"><Select value={String(cfg.resolution)} onChange={(v) => set("resolution", +v)} options={["768", "1024", "1536"].map((x) => ({ value: x, label: `${x}²` }))} /></Field>
                <Field label="Defective fraction"><input className="input num" type="number" step={0.05} min={0} max={1} value={cfg.defect_rate} onChange={(e) => set("defect_rate", +e.target.value)} /></Field>
                <Field label="Counterfactual pairs"><input className="input num" type="number" min={0} value={cfg.counterfactual_pairs} onChange={(e) => set("counterfactual_pairs", +e.target.value)} /></Field>
                <Field label="Robustness boards" hint="×8 variants"><input className="input num" type="number" min={0} value={cfg.robustness_boards} onChange={(e) => set("robustness_boards", +e.target.value)} /></Field>
              </div>
              <Field label={`Perturbation level · ${cfg.perturbation_level.toFixed(2)}`} hint="Scales glare, blur, noise, perspective, resolution loss and occlusion">
                <input type="range" min={0} max={1} step={0.05} value={cfg.perturbation_level} onChange={(e) => set("perturbation_level", +e.target.value)} className="w-full accent-teal-400" />
              </Field>
              <div>
                <div className="label mb-1">Difficulty mix (target)</div>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  {["easy", "medium", "hard", "expert"].map((k) => (
                    <label key={k} className="text-[11px] text-slate-500">{k}
                      <input className="input num mt-0.5" type="number" step={0.05} min={0} value={diff[k] ?? 0} onChange={(e) => set("difficulty_distribution", { ...diff, [k]: +e.target.value })} />
                    </label>
                  ))}
                </div>
              </div>
              <div>
                <div className="label mb-1 flex justify-between"><span>Defect types</span>
                  <button className="text-teal-600 dark:text-signal" onClick={() => set("defect_types", cfg.defect_types.length === DEFECTS.length ? [] : DEFECTS)}>toggle all</button></div>
                <div className="flex flex-wrap gap-1">
                  {DEFECTS.map((d) => (
                    <Chip key={d} active={cfg.defect_types.includes(d)} onClick={() => set("defect_types", cfg.defect_types.includes(d) ? cfg.defect_types.filter((x: string) => x !== d) : [...cfg.defect_types, d])}>
                      <span className={PHYSICAL.has(d) ? "" : "italic"}>{human(d)}</span>
                    </Chip>
                  ))}
                </div>
                <div className="mt-1 text-[10px] text-slate-500">upright = physical · italic = assembly/logical</div>
              </div>
              <div className="grid grid-cols-3 gap-2">
                {["train", "validation", "test"].map((k) => (
                  <label key={k} className="text-[11px] text-slate-500">{k}
                    <input className="input num mt-0.5" type="number" step={0.05} value={cfg.splits[k]} onChange={(e) => set("splits", { ...cfg.splits, [k]: +e.target.value })} />
                  </label>
                ))}
              </div>
              <ErrorNote error={err} />
              <Button variant="primary" className="w-full justify-center" onClick={start} loading={busy}><Play className="h-4 w-4" /> Start generation</Button>
            </div>
          )}
        </Card>
        <Card title="Datasets" subtitle="Generation runs in the background; progress updates live" className="lg:col-span-2" bodyClass="p-0">
          {!list.data?.length ? <div className="p-4"><Empty title="No datasets yet">Start with the default demo configuration (5 images, ~20 questions).</Empty></div> : (
            <div className="divide-y divide-slate-100 dark:divide-ink-800">
              {list.data.map((d) => (
                <div key={d.id} onClick={() => d.status === "completed" && setSelected(d.id)}
                  className={`cursor-pointer px-4 py-3 transition hover:bg-slate-50 dark:hover:bg-ink-850 ${selected === d.id ? "bg-signal/5" : ""}`}>
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2 text-sm"><span className="font-medium">{d.name}</span><Badge>v{d.version}</Badge>
                      {d.kind !== "synthetic" && <Badge tone="blue">real transfer</Badge>}<span className="num text-xs text-slate-500">{d.id}</span></div>
                    <div className="flex items-center gap-2">
                      <Badge tone={d.status === "completed" ? "signal" : d.status === "failed" ? "rose" : "amber"}>{d.status}</Badge>
                      {d.status !== "running" && <button title="delete" onClick={async (e) => { e.stopPropagation(); if (confirm(`Delete ${d.name} v${d.version}?`)) { await api.del(`/api/datasets/${d.id}`); list.reload(); } }}
                        className="text-slate-400 hover:text-rosex"><Trash2 className="h-3.5 w-3.5" /></button>}
                    </div>
                  </div>
                  {(d.status === "running" || d.status === "pending") && <div className="mt-2"><Progress value={d.progress} /><div className="mt-1 text-[11px] text-slate-500">{d.message}</div></div>}
                  {d.status === "completed" && (
                    <div className="num mt-1 flex flex-wrap gap-x-4 text-[11px] text-slate-500">
                      <span>{d.stats?.images} images</span>{d.stats?.by_domain_images?.chart ? <span>{d.stats.by_domain_images.chart} charts</span> : null}<span>{d.stats?.questions} questions</span><span>{d.stats?.defective_images ?? "—"} defective / {d.stats?.normal_images ?? "—"} control</span>
                      <span>{d.stats?.counterfactual_pairs ?? 0} CF pairs</span><span>{d.stats?.rejected_candidates ?? 0} rejected candidates</span><span>seed {d.seed}</span><span>{fmtDate(d.created_at)}</span>
                    </div>
                  )}
                  {d.status === "failed" && <div className="mt-1 text-xs text-rosex">{d.message}</div>}
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {current && current.status === "completed" && (
        <div className="mt-6">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-sm font-semibold">Inspect generated images · {current.name} v{current.version}</h2>
          </div>
          <div className="mb-3 flex gap-2 overflow-x-auto pb-2">
            {samples.data?.items?.map((s: any) => (
              <button key={s.id} onClick={() => setSampleId(s.id)}
                className={`relative h-20 w-20 shrink-0 overflow-hidden rounded-md border ${sampleId === s.id ? "border-signal ring-1 ring-signal" : "border-slate-200 dark:border-ink-700"}`}>
                <img src={s.image_url} loading="lazy" className="h-full w-full object-cover" />
                <span className="num absolute bottom-0 left-0 right-0 bg-black/60 px-1 text-[9px] text-slate-200">{s.board_id}</span>
              </button>
            ))}
          </div>
          {sampleId && <SampleInspector sampleId={sampleId} />}
        </div>
      )}
    </div>
  );
}
