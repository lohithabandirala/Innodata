import { useEffect, useMemo, useState } from "react";
import { useApi } from "@/hooks/useApi";
import { qs } from "@/services/api";
import { Badge, Button, Card, Chip, Empty, ErrorNote, Field, MockBadge, PageHeader, Select, Table } from "@/components/ui";
import { DatasetPicker } from "@/components/DatasetPicker";
import { ImageViewer } from "@/components/ImageViewer";
import { CalibrationChart, CapabilityBars, CapabilityRadar, ConfusionMatrix, Histogram, MultiLine } from "@/charts";
import { ALL_CAPABILITIES, CHART_CAPABILITIES, CHART_CAP_LABEL, ans, capLabel, human, pct } from "@/lib/utils";

const FAILS = ["chart_wrong_element", "chart_value_misread", "chart_order_error", "chart_trend_error", "chart_text_misread", "object_missed", "incorrect_object_type", "counting_error", "defect_not_detected", "incorrect_defect_classification", "incorrect_position",
  "incorrect_orientation", "incorrect_spatial_relation", "reasoning_failure", "unsupported_or_hallucinated_observation", "invalid_response_format", "api_failure"];
const DIFF_ORDER = ["easy", "medium", "hard", "expert", "real"];
const ROB_ORDER = ["original", "low_light", "high_glare", "blurred", "rotated", "noisy", "low_resolution", "occluded", "jpeg", "noise", "blur"];

export default function Analysis() {
  const [ds, setDs] = useState("");
  const caps = useApi<any>(`/api/analytics/capabilities${qs({ dataset_id: ds })}`, [ds]);
  const all = caps.data?.models || [];
  const [hidden, setHidden] = useState<string[]>([]);
  const models = all.filter((m: any) => !hidden.includes(m.model_config_id));
  const [focus, setFocus] = useState("");
  useEffect(() => { if (all.length && !all.find((m: any) => m.model_config_id === focus)) setFocus(all[0].model_config_id); }, [caps.data]);
  const fm = all.find((m: any) => m.model_config_id === focus);
  const name = (m: any) => `${m.model}${m.is_mock ? " (mock)" : ""}`;
  const capScores = (m: any) => Object.fromEntries(Object.entries(m.capabilities || {}).map(([k, v]: any) => [k, v.score]));

  const countHist = useMemo(() => {
    const d = fm?.count_error_distribution || {};
    return Object.entries(d).map(([k, v]: any) => ({ bin: (+k > 0 ? "+" : "") + k, count: v })).sort((a, b) => +a.bin - +b.bin);
  }, [fm]);
  const iouHist = useMemo(() => {
    const vals: number[] = fm?.iou_values || [];
    const bins = Array.from({ length: 10 }, (_, i) => ({ bin: `${(i / 10).toFixed(1)}`, count: 0 }));
    vals.forEach((v) => (bins[Math.min(9, Math.floor(v * 10))].count += 1));
    return bins;
  }, [fm]);

  return (
    <div>
      <PageHeader eyebrow="Research analysis" title="Where do models actually fail?">
        Capability profiles, error structure, robustness and counterfactual sensitivity — computed from stored responses for the latest completed run of each model.
      </PageHeader>
      <Card bodyClass="p-3">
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-full sm:w-72"><Field label="Dataset"><DatasetPicker allowAll value={ds} onChange={setDs} /></Field></div>
          <div className="flex flex-wrap gap-1">
            {all.map((m: any) => <Chip key={m.model_config_id + m.run_id} active={!hidden.includes(m.model_config_id)} onClick={() => setHidden(hidden.includes(m.model_config_id) ? hidden.filter((x) => x !== m.model_config_id) : [...hidden, m.model_config_id])}>{name(m)}</Chip>)}
          </div>
        </div>
      </Card>
      {!all.length ? <div className="mt-4"><Empty title="No evaluation results yet">Charts populate from real stored responses only.</Empty></div> : (
        <>
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <Card title="Visual-capability radar" subtitle="Accuracy per capability (0–100)"><CapabilityRadar models={models.map((m: any) => ({ name: name(m), scores: capScores(m) }))} /></Card>
            <Card title="Per-category accuracy"><CapabilityBars height={320} models={models.map((m: any) => ({ name: name(m), scores: capScores(m) }))} /></Card>
            <Card title="Difficulty vs accuracy" subtitle="Difficulty computed from measured visual properties + reasoning depth">
              <MultiLine series={models.map((m: any) => ({ name: name(m), points: DIFF_ORDER.filter((d) => m.by_difficulty?.[d]).map((d) => ({ x: d, y: +(m.by_difficulty[d].accuracy * 100).toFixed(1) })) }))} />
            </Card>
            <Card title="Robustness degradation" subtitle="Accuracy on controlled variants of the same boards">
              {models.some((m: any) => m.robustness) ? (
                <MultiLine series={models.filter((m: any) => m.robustness).map((m: any) => ({ name: name(m), points: ROB_ORDER.filter((c) => m.robustness.conditions[c]).map((c) => ({ x: human(c), y: +(m.robustness.conditions[c].accuracy * 100).toFixed(1) })) }))} />
              ) : <Empty title="No robustness questions in these runs" />}
            </Card>
          </div>

          {models.some((m: any) => m.by_chart_type && Object.keys(m.by_chart_type).length) && <ChartBreakdown models={models} name={name} />}

          <div className="mb-2 mt-6 flex items-center gap-3">
            <h2 className="text-sm font-semibold">Error structure for</h2>
            <div className="w-full sm:w-72"><Select value={focus} onChange={setFocus} options={all.map((m: any) => ({ value: m.model_config_id, label: name(m) }))} /></div>
            {fm?.is_mock && <MockBadge />}
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card title="Defect confusion matrix" subtitle="Gold defect type vs predicted (defect-type questions)" className="lg:col-span-2"><ConfusionMatrix cells={fm?.defect_confusion || []} /></Card>
            <Card title="Failure categories">
              <div className="space-y-1.5">
                {Object.entries(fm?.failures || {}).sort((a: any, b: any) => b[1] - a[1]).map(([k, v]: any) => {
                  const tot = Object.values(fm.failures).reduce((a: any, b: any) => a + b, 0) as number;
                  return (
                    <div key={k}><div className="flex justify-between text-xs"><span>{human(k)}</span><span className="num text-slate-500">{v}</span></div>
                      <div className="h-1 rounded bg-slate-200 dark:bg-ink-700"><div className="h-1 rounded bg-rosex/80" style={{ width: `${(v / tot) * 100}%` }} /></div></div>
                  );
                })}
              </div>
            </Card>
            <Card title="Counting error distribution" subtitle="predicted − gold"><Histogram data={countHist} xLabel="error" /></Card>
            <Card title="Localization IoU distribution" subtitle={`${fm?.iou_values?.length || 0} bounding-box answers`}><Histogram data={iouHist} color="#60a5fa" xLabel="IoU" /></Card>
            <Card title="Confidence calibration" subtitle={fm?.calibration ? `Brier ${fm.calibration.brier.toFixed(3)} · ECE ${fm.calibration.ece.toFixed(3)}` : "no confidences reported"}>
              {fm?.calibration ? <CalibrationChart series={[{ name: name(fm), bins: fm.calibration.bins }]} /> : <Empty title="No confidence values" />}
            </Card>
          </div>
          <Card className="mt-4" title="Counterfactual sensitivity" subtitle="Pairs of near-identical images differing in one visual property; identical questions on both">
            {models.some((m: any) => m.counterfactual) ? (
              <Table head={["Model", "Question pairs", "Pair accuracy (both right)", "Sensitivity (answer changed)", "By kind"]}>
                {models.filter((m: any) => m.counterfactual).map((m: any) => (
                  <tr key={m.model_config_id}>
                    <td className="px-3 py-2">{name(m)}</td><td className="num px-3 py-2">{m.counterfactual.pairs}</td>
                    <td className="num px-3 py-2">{pct(m.counterfactual.pair_accuracy)}</td><td className="num px-3 py-2">{pct(m.counterfactual.sensitivity)}</td>
                    <td className="px-3 py-2 text-xs">{Object.entries(m.counterfactual.by_kind).map(([k, v]: any) => <Badge key={k} className="mr-1">{human(k)} {v.both_correct}/{v.pairs}</Badge>)}</td>
                  </tr>
                ))}
              </Table>
            ) : <Empty title="No counterfactual questions in these runs" />}
          </Card>
          <FailureGallery models={all} />
        </>
      )}
    </div>
  );
}

function FailureGallery({ models }: { models: any[] }) {
  const [model, setModel] = useState("");
  const [cap, setCap] = useState("");
  const [cat, setCat] = useState("");
  const [page, setPage] = useState(0);
  const [cmpQ, setCmpQ] = useState<string | null>(null);
  const runIds = models.map((m) => m.run_id);
  const path = `/api/analytics/failures${qs({ model_id: model, capability: cap, failure_category: cat, limit: 6, offset: page * 6 })}`;
  const f = useApi<any>(path, [path]);
  const cmp = useApi<any>(cmpQ ? `/api/analytics/compare/${cmpQ}` : null, [cmpQ]);
  useEffect(() => setPage(0), [model, cap, cat]);
  const items = (f.data?.items || []).filter((x: any) => runIds.includes(x.run_id) || !runIds.length);
  return (
    <Card className="mt-4" title="Failure gallery" subtitle="Images where a model answered incorrectly. Teal box = reference evidence; rose box = model's claimed evidence."
      actions={<span className="num text-xs text-slate-500">{f.data?.total ?? 0} failures</span>}>
      <ErrorNote error={f.error} />
      <div className="mb-3 grid gap-2 md:grid-cols-3">
        <Select value={model} onChange={setModel} options={[{ value: "", label: "all models" }, ...Array.from(new Map(models.map((m) => [m.model_config_id, m])).values()).map((m: any) => ({ value: m.model_config_id, label: m.model }))]} />
        <Select value={cap} onChange={setCap} options={[{ value: "", label: "all capabilities" }, ...ALL_CAPABILITIES.map((c) => ({ value: c, label: capLabel(c) }))]} />
        <Select value={cat} onChange={setCat} options={[{ value: "", label: "all error types" }, ...FAILS.map((c) => ({ value: c, label: human(c) }))]} />
      </div>
      {!items.length ? <Empty title="No failures match" /> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {items.map((x: any) => (
            <div key={x.response_id} className="rounded-lg border border-slate-200 p-2 dark:border-ink-700">
              <ImageViewer sampleId={x.sample_id} allowOverlay={false} height={230}
                highlight={[{ bbox: x.evidence_bbox, color: "#5eead4", label: "reference" }, { bbox: x.model_evidence_bbox, norm: true, color: "#fb7185", label: "model" }]} />
              <div className="mt-2 flex flex-wrap gap-1"><Badge tone="violet">{capLabel(x.capability)}</Badge>{x.chart_type && <Badge tone="blue">{x.chart_type}</Badge>}<Badge tone="rose">{human(x.failure_category)}</Badge><Badge>{x.difficulty}</Badge></div>
              <div className="mt-1.5 text-xs">{x.question_text}</div>
              <div className="num mt-1.5 grid grid-cols-2 gap-2 text-[11px]">
                <div><div className="label">reference</div><div className="text-teal-700 dark:text-signal">{ans(x.gold_answer)}</div></div>
                <div><div className="label">model ({x.model_config_id.split(":")[1]})</div><div className="text-rosex">{x.status === "ok" ? ans(x.model_answer) : x.status}</div></div>
              </div>
              <Button size="sm" variant="ghost" className="mt-1" onClick={() => setCmpQ(x.question_id)}>compare across models →</Button>
            </div>
          ))}
        </div>
      )}
      <div className="mt-3 flex justify-between">
        <Button size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>Prev</Button>
        <Button size="sm" disabled={(page + 1) * 6 >= (f.data?.total || 0)} onClick={() => setPage(page + 1)}>Next</Button>
      </div>
      {cmpQ && cmp.data && (
        <div className="mt-4 rounded-lg border border-signal/30 bg-signal/5 p-3">
          <div className="flex items-center justify-between"><div className="text-sm font-medium">{cmp.data.question.text}</div><Button size="sm" variant="ghost" onClick={() => setCmpQ(null)}>close</Button></div>
          <div className="num mt-1 text-xs text-teal-700 dark:text-signal">reference: {ans(cmp.data.gold_answer)}</div>
          <Table className="mt-2" head={["Model", "Repeat", "Answer", "Correct", "Error type", "Confidence"]}>
            {cmp.data.responses.map((r: any, i: number) => (
              <tr key={i}><td className="px-3 py-1.5 text-xs">{r.model} {r.is_mock && <MockBadge />}</td><td className="num px-3 py-1.5 text-xs">{r.repeat}</td>
                <td className="num px-3 py-1.5 text-xs">{ans(r.answer)}</td><td className="px-3 py-1.5 text-xs">{r.is_correct ? "✓" : "✗"}</td>
                <td className="px-3 py-1.5 text-xs">{human(r.failure_category)}</td><td className="num px-3 py-1.5 text-xs">{r.confidence ?? "—"}</td></tr>
            ))}
          </Table>
        </div>
      )}
    </Card>
  );
}

function ChartBreakdown({ models, name }: { models: any[]; name: (m: any) => string }) {
  const cm = models.filter((m) => m.by_chart_type && Object.keys(m.by_chart_type).length);
  const types = Array.from(new Set(cm.flatMap((m) => Object.keys(m.by_chart_type)))).sort();
  const templates = Array.from(new Set(cm.flatMap((m) => Object.keys(m.by_template || {}).filter((t) => t.startsWith("chart_"))))).sort();
  const caps = CHART_CAPABILITIES.filter((c) => cm.some((m) => m.capabilities?.[c]));
  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-2">
      <Card title="Chart understanding · capability profile" subtitle="Accuracy per chart capability (domain = chart)">
        <CapabilityBars height={300} caps={caps} labels={CHART_CAP_LABEL} models={cm.map((m) => ({ name: name(m), scores: Object.fromEntries(caps.map((c) => [c, m.capabilities?.[c]?.score])) }))} />
      </Card>
      <Card title="Accuracy by chart type" subtitle="Reference answers computed from exact chart data" bodyClass="p-0">
        <Table head={["Model", "Chart score", ...types]}>
          {cm.map((m) => (
            <tr key={m.model_config_id}>
              <td className="px-3 py-2 text-xs">{name(m)}</td>
              <td className="num px-3 py-2 text-xs">{m.domain_scores?.chart ?? "—"}</td>
              {types.map((t) => <td key={t} className="num px-3 py-2 text-xs">{m.by_chart_type[t] ? `${pct(m.by_chart_type[t].accuracy, 0)} · n=${m.by_chart_type[t].n}` : "—"}</td>)}
            </tr>
          ))}
        </Table>
      </Card>
      <Card title="Accuracy by chart question template" className="lg:col-span-2" bodyClass="p-0">
        <Table head={["Template", ...cm.map((m) => name(m))]}>
          {templates.map((t) => (
            <tr key={t}>
              <td className="num px-3 py-1.5 text-xs">{t.replace(/^chart_/, "")}</td>
              {cm.map((m) => { const v = m.by_template?.[t]; return <td key={m.model_config_id} className="num px-3 py-1.5 text-xs">{v ? `${pct(v.accuracy, 0)} · n=${v.n}` : "—"}</td>; })}
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}
