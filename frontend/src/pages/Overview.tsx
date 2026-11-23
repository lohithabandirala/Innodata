import { Link } from "react-router-dom";
import { Activity, Boxes, Cpu, HelpCircle, Image as ImageIcon, PlayCircle } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { Badge, Card, Empty, ErrorNote, MockBadge, PageHeader, Stat } from "@/components/ui";
import { CapabilityBars, DistributionBars, Donut, LeaderboardBars, MultiLine } from "@/charts";
import { fmtDate } from "@/lib/utils";

export default function Overview() {
  const ov = useApi<any>("/api/analytics/overview");
  const lb = useApi<any>("/api/analytics/leaderboard");
  const d = ov.data;
  const rows = lb.data?.rows || [];
  return (
    <div>
      <PageHeader eyebrow="BoardSight-Bench · research overview" title="Benchmarking visual intelligence in multimodal models">
        Can vision-language models genuinely understand complex industrial images, or do they only recognise familiar parts? Synthetic PCB scenes,
        verifiable questions and independently computed reference answers measure counting, defect identification, spatial relations, orientation,
        localization and multi-step reasoning.
      </PageHeader>
      <ErrorNote error={ov.error} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Stat label="Generated images" value={d?.total_images ?? "—"} icon={<ImageIcon className="h-4 w-4" />} hint={`${d?.total_datasets ?? 0} datasets`} />
        <Stat label="Questions" value={d?.total_questions ?? "—"} icon={<HelpCircle className="h-4 w-4" />} hint="ground truth from scene graph" />
        <Stat label="Evaluated models" value={d?.evaluated_models ?? "—"} icon={<Cpu className="h-4 w-4" />} hint={`${d?.evaluated_real_models ?? 0} non-mock`} />
        <Stat label="Completed runs" value={d?.completed_runs ?? "—"} icon={<PlayCircle className="h-4 w-4" />} hint={`${d?.total_runs ?? 0} total`} />
        <Stat label="Model responses" value={d?.total_responses ?? "—"} icon={<Activity className="h-4 w-4" />}
          hint={d?.latest_run ? <>latest {fmtDate(d.latest_run.completed_at)} {d.latest_run.is_mock && <MockBadge />}</> : "no runs yet"} />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-3" title="Model leaderboard" subtitle="Overall visual-understanding score (0–100), latest completed run per model and dataset"
          actions={<Link to="/leaderboard" className="text-xs text-teal-600 hover:underline dark:text-signal">full table →</Link>}>
          {rows.length ? (
            <>
              <LeaderboardBars rows={rows.filter((r: any) => r.overall_score != null).map((r: any) => ({ name: r.model, score: r.overall_score, mock: r.is_mock }))} />
              {rows.some((r: any) => r.is_mock) && !rows.some((r: any) => !r.is_mock) && (
                <p className="mt-2 text-xs text-amber-600 dark:text-amberx">Only mock baselines have been evaluated. Configure a provider key to evaluate real models.</p>
              )}
            </>
          ) : <Empty title="No evaluation results yet">Run an evaluation in the Evaluation Lab. Nothing is shown until real results exist.</Empty>}
        </Card>
        <Card className="lg:col-span-2" title="Performance by visual capability" subtitle="Accuracy per capability">
          {rows.length ? (
            <CapabilityBars height={300} models={rows.slice(0, 5).map((r: any) => ({ name: r.model, scores: r }))} />
          ) : <Empty title="Awaiting results" />}
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card title="Question distribution" subtitle="By visual capability">
          {d && Object.keys(d.question_distribution).length ? <DistributionBars data={d.question_distribution} /> : <Empty title="No questions yet" />}
        </Card>
        <Card title="Defect distribution" subtitle="Injected defects across all images">
          {d && Object.keys(d.defect_distribution).length ? <DistributionBars data={d.defect_distribution} color="#fb7185" horizontal height={200} /> : <Empty title="No defects yet" />}
        </Card>
        <Card title="Difficulty distribution" subtitle="Computed from measured visual properties">
          {d && Object.keys(d.difficulty_distribution).length ? <Donut data={d.difficulty_distribution} /> : <Empty title="No questions yet" />}
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Dataset generation" subtitle="Versioned datasets">
          {d?.datasets?.length ? (
            <div className="divide-y divide-slate-100 dark:divide-ink-800">
              {d.datasets.slice(0, 6).map((x: any) => (
                <div key={x.id} className="flex items-center justify-between py-2 text-sm">
                  <div className="flex items-center gap-2"><Boxes className="h-4 w-4 text-slate-400" /><span className="font-medium">{x.name}</span><Badge>v{x.version}</Badge>
                    <span className="num text-xs text-slate-500">{x.id}</span></div>
                  <div className="num flex items-center gap-4 text-xs text-slate-500">
                    <span>{x.images ?? "—"} img</span><span>{x.questions ?? "—"} q</span>
                    <Badge tone={x.status === "completed" ? "signal" : x.status === "failed" ? "rose" : "amber"}>{x.status}</Badge>
                  </div>
                </div>
              ))}
            </div>
          ) : <Empty title="No datasets yet"><Link className="text-teal-600 dark:text-signal" to="/studio">Generate the demo dataset →</Link></Empty>}
        </Card>
        <Card title="Benchmark activity" subtitle="Model responses recorded per day">
          {d?.activity?.length ? <MultiLine series={[{ name: "responses", points: d.activity.map((a: any) => ({ x: a.date, y: a.responses })) }]} yUnit="" yDomain={[0, "auto" as any]} height={200} />
            : <Empty title="No activity yet" />}
        </Card>
      </div>
    </div>
  );
}
