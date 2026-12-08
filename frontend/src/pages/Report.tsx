import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { api, download } from "@/services/api";
import { Button, Card, Empty, ErrorNote, Field, PageHeader, Select, Spinner } from "@/components/ui";
import { Markdown } from "@/components/Markdown";

export default function Report() {
  const runs = useApi<any[]>("/api/evaluations");
  const done = (runs.data || []).filter((r) => r.status === "completed");
  const [id, setId] = useState("");
  const [md, setMd] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => { if (!id && done.length) setId(done[0].id); }, [runs.data]);
  useEffect(() => {
    if (!id) return;
    setLoading(true); setErr(null);
    api.get<string>(`/api/export/report/${id}`).then(setMd).catch((e) => setErr(e.message)).finally(() => setLoading(false));
  }, [id]);
  return (
    <div>
      <PageHeader eyebrow="Research report" title="Generated research report"
        actions={id && <>
          <Button onClick={() => download(`/api/export/report/${id}`, `report_${id}.md`)}><Download className="h-4 w-4" />Markdown</Button>
          <Button onClick={() => download(`/api/export/report/${id}?format=json`, `report_${id}.json`)}><Download className="h-4 w-4" />JSON</Button>
        </>}>
        Built only from stored results: objective, methodology, dataset characteristics, model comparison, category findings, failures, robustness, limitations and future work.
      </PageHeader>
      <div className="mb-4 w-full sm:w-96"><Field label="Completed run"><Select value={id} onChange={setId} options={done.map((r) => ({ value: r.id, label: `${r.id}${r.is_mock ? " (mock)" : ""} · ${r.model_ids.length} model(s)` }))} /></Field></div>
      <ErrorNote error={err} />
      <Card>{!done.length ? <Empty title="No completed runs yet" /> : loading ? <Spinner /> : md ? <article className="mx-auto max-w-4xl"><Markdown text={md} /></article> : null}</Card>
    </div>
  );
}
