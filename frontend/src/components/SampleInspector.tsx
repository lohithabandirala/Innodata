import { useApi } from "@/hooks/useApi";
import { ImageViewer } from "@/components/ImageViewer";
import { Badge, Card, ErrorNote, Spinner } from "@/components/ui";
import { CAP_LABEL, ans, human, pct } from "@/lib/utils";
import { EyeOff, ShieldCheck } from "lucide-react";

export function SampleInspector({ sampleId }: { sampleId: string }) {
  const s = useApi<any>(`/api/samples/${sampleId}`, [sampleId]);
  const q = useApi<any[]>(`/api/samples/${sampleId}/questions?include_gold=true`, [sampleId]);
  const ra = s.data?.render_annotations;
  const spec = s.data?.scene_spec;
  return (
    <div className="grid gap-4 2xl:grid-cols-5">
      <div className="2xl:col-span-3">
        <Card title={<span className="num">{s.data?.board_id ?? sampleId}</span>}
          subtitle={s.data ? `${s.data.width}×${s.data.height} · ${s.data.split} split · variant ${s.data.variant}${s.data.pair_role ? " · " + s.data.pair_role : ""}` : ""}
          actions={s.data && <Badge tone={s.data.is_defective ? "rose" : "signal"}>{s.data.is_defective ? "defective" : "control"}</Badge>}>
          <ImageViewer sampleId={sampleId} />
          <div className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-500"><EyeOff className="h-3 w-3" />
            Models receive only the plain RGB image and the question text. Overlays and answers below are inspector-only.</div>
        </Card>
      </div>
      <div className="space-y-4 2xl:col-span-2">
        <Card title="Scene metadata" subtitle="From the scene specification and rendered annotations">
          {!s.data ? <Spinner /> : !spec ? <ErrorNote error="Scene metadata requires inspector access." /> : (
            <div className="grid grid-cols-1 gap-x-6 gap-y-0.5 text-xs md:grid-cols-2 2xl:grid-cols-1">
              {[
                ["Seed", spec.seed], ["Generator", spec.generator_version], ["Design", spec.design_id], ["Board", `${spec.board?.color_name} · ${spec.board?.copper_finish}`],
                ["Density", spec.density], ["Components", ra?.quality_metrics?.component_count], ["Light intensity", ra?.quality_metrics?.light_intensity?.toFixed(2)],
                ["Glare", ra?.quality_metrics?.glare_strength?.toFixed(2)], ["Blur σ", ra?.quality_metrics?.blur_sigma?.toFixed(2)], ["Noise σ", ra?.quality_metrics?.noise_std?.toFixed(1)],
                ["Downscale", ra?.quality_metrics?.downscale?.toFixed(2)], ["Perspective", ra?.quality_metrics?.perspective], ["Camera rot.", `${ra?.quality_metrics?.camera_rotation_deg?.toFixed(1)}°`],
                ["Occluded", pct(ra?.quality_metrics?.occluded_fraction)], ["Visual difficulty", `${s.data.visual_difficulty?.toFixed(3)} (${s.data.difficulty})`], ["Checksum", s.data.checksum?.slice(0, 12)],
              ].map(([k, v]) => (
                <div key={k as string} className="flex justify-between gap-2 border-b border-slate-100 py-0.5 dark:border-ink-800"><span className="text-slate-500">{k}</span><span className="num truncate text-right" title={String(v ?? "")}>{v ?? "—"}</span></div>
              ))}
            </div>
          )}
        </Card>
        {ra?.defects?.length > 0 && (
          <Card title="Defects & evidence checks" bodyClass="p-0">
            <div className="divide-y divide-slate-100 dark:divide-ink-800">
              {ra.defects.map((d: any) => (
                <div key={d.id} className="flex items-center justify-between px-4 py-2 text-xs">
                  <div><span className="font-medium">{human(d.category)}</span> <span className="text-slate-500">· {d.severity}</span></div>
                  <div className="num flex items-center gap-2 text-slate-500">
                    <span>vis {pct(d.visible_fraction, 0)}</span><span>ΔRGB {d.contrast?.toFixed(0)}</span>
                    {d.observable ? <Badge tone="signal"><ShieldCheck className="h-3 w-3" />observable</Badge> : <Badge tone="amber">{human(d.rejection_reason)}</Badge>}
                  </div>
                </div>
              ))}
            </div>
          </Card>
        )}
        <Card title="Questions & reference answers" subtitle="Ground truth computed by the scene-graph engine — never sent to models" bodyClass="p-0">
          <ErrorNote error={q.error} />
          <div className="max-h-[420px] divide-y divide-slate-100 overflow-y-auto dark:divide-ink-800">
            {q.data?.map((x) => (
              <div key={x.question_id} className="px-4 py-2.5">
                <div className="mb-1 flex flex-wrap items-center gap-1.5">
                  <Badge tone="violet">{CAP_LABEL[x.capability]}</Badge><Badge>{x.difficulty}</Badge><Badge>{x.answer_type}</Badge>
                  {x.set_kind !== "standard" && <Badge tone="blue">{x.set_kind}</Badge>}
                </div>
                <div className="text-[13px]">{x.question_text}</div>
                <div className="num mt-1 text-xs text-teal-700 dark:text-signal">gold: {ans(x.gold_answer)} <span className="text-slate-500">· {x.evaluation_method}</span></div>
              </div>
            ))}
            {q.data && !q.data.length && <div className="p-4 text-xs text-slate-500">No questions passed validation for this image.</div>}
          </div>
        </Card>
      </div>
    </div>
  );
}
