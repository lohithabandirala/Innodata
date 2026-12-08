import { useEffect, useState } from "react";
import { useApi } from "@/hooks/useApi";
import { api, qs } from "@/services/api";
import { Badge, Button, Card, Chip, Empty, ErrorNote, Field, PageHeader, Stat } from "@/components/ui";
import { DatasetPicker } from "@/components/DatasetPicker";
import { ImageViewer } from "@/components/ImageViewer";
import { CAP_LABEL, ans, human, pct , capLabel } from "@/lib/utils";

export default function Review() {
  const [ds, setDs] = useState("");
  const [seed, setSeed] = useState(0);
  const [reviewer, setReviewer] = useState(localStorage.getItem("boardsight.reviewer") || "");
  const sample = useApi<any>(ds ? `/api/review/sample${qs({ dataset_id: ds, n: 24, seed })}` : null, [ds, seed]);
  const summary = useApi<any>(ds ? `/api/review/summary?dataset_id=${ds}` : null, [ds]);
  const [idx, setIdx] = useState(0);
  const [flags, setFlags] = useState<string[]>([]);
  const [answer, setAnswer] = useState("");
  const [comment, setComment] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const items = sample.data?.items || [];
  const q = items[idx];
  useEffect(() => { setIdx(0); }, [ds, seed]);
  useEffect(() => { setFlags([]); setAnswer(""); setComment(""); }, [idx]);

  const submit = async (verdict: "ok" | "flagged") => {
    setErr(null);
    if (!reviewer) return setErr("Enter a reviewer name first.");
    localStorage.setItem("boardsight.reviewer", reviewer);
    let ra: any = null;
    if (answer.trim()) { try { ra = JSON.parse(answer); } catch { ra = answer.trim(); } }
    try {
      await api.post("/api/review", { question_id: q.question_id, reviewer, verdict, flags, reviewer_answer: ra, comment: comment || null });
      summary.reload();
      setIdx((i) => Math.min(items.length - 1, i + 1));
    } catch (e: any) { setErr(e.message); }
  };
  const s = summary.data;
  return (
    <div>
      <PageHeader eyebrow="Human quality assurance" title="Manual review of the synthetic pipeline">
        Review a stratified sample (capability × difficulty). Answer the question yourself before revealing the reference, then flag problems. Reviews validate the generator — they never replace its ground truth.
      </PageHeader>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Reviews" value={s?.reviews ?? 0} /><Stat label="Questions reviewed" value={s?.questions_reviewed ?? 0} />
        <Stat label="Flagged" value={s?.flagged ?? 0} /><Stat label="OK rate" value={pct(s?.ok_rate)} />
        <Stat label="Answer agreement" value={pct(s?.answer_agreement)} hint={`n = ${s?.answer_agreement_n ?? 0} blind answers`} />
      </div>
      <Card className="mt-4" bodyClass="p-3">
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-full sm:w-72"><Field label="Dataset"><DatasetPicker value={ds} onChange={setDs} /></Field></div>
          <div className="w-48"><Field label="Reviewer"><input className="input" value={reviewer} onChange={(e) => setReviewer(e.target.value)} placeholder="your name" /></Field></div>
          <Button onClick={() => setSeed(seed + 1)}>New stratified sample</Button>
          {s?.flags && Object.entries(s.flags).map(([k, v]: any) => <Badge key={k} tone="amber">{human(k)} {v}</Badge>)}
        </div>
      </Card>
      <ErrorNote error={sample.error} />
      {!q ? <div className="mt-4"><Empty title="No sample yet" /></div> : (
        <div className="mt-4 grid gap-4 xl:grid-cols-5">
          <div className="xl:col-span-3"><Card title={`Item ${idx + 1} / ${items.length}`} actions={<><Button size="sm" disabled={idx === 0} onClick={() => setIdx(idx - 1)}>Prev</Button><Button size="sm" disabled={idx >= items.length - 1} onClick={() => setIdx(idx + 1)}>Next</Button></>}>
            <ImageViewer sampleId={q.image_id} height={560} />
          </Card></div>
          <div className="xl:col-span-2"><Card title="Question">
            <div className="mb-2 flex flex-wrap gap-1"><Badge tone="violet">{capLabel(q.capability)}</Badge><Badge>{q.difficulty}</Badge><Badge>{q.answer_type}</Badge>{q.reviewed && <Badge tone="signal">reviewed</Badge>}</div>
            <p className="text-sm">{q.question_text}</p>
            {q.options && <p className="num mt-1 text-[11px] text-slate-500">options: {q.options.join(", ")}</p>}
            <Field label="Your blind answer (optional)"><input className="input num" value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder='e.g. 3, "yes", "upper_left"' /></Field>
            <details className="mt-3 rounded border border-slate-200 p-2 text-xs dark:border-ink-700"><summary className="cursor-pointer text-slate-500">Reveal reference answer</summary>
              <div className="num mt-1 text-teal-700 dark:text-signal">{ans(q.gold_answer)}</div></details>
            <div className="label mb-1 mt-3">Flags</div>
            <div className="flex flex-wrap gap-1">{(sample.data?.flags || []).map((f: string) => <Chip key={f} active={flags.includes(f)} onClick={() => setFlags(flags.includes(f) ? flags.filter((x) => x !== f) : [...flags, f])}>{human(f)}</Chip>)}</div>
            <Field label="Comment"><textarea className="input mt-1 h-16" value={comment} onChange={(e) => setComment(e.target.value)} /></Field>
            <ErrorNote error={err} />
            <div className="mt-3 flex gap-2"><Button variant="primary" onClick={() => submit("ok")} disabled={flags.length > 0}>Looks correct</Button><Button variant="danger" onClick={() => submit("flagged")} disabled={!flags.length}>Submit flags</Button></div>
          </Card></div>
        </div>
      )}
    </div>
  );
}
