import { useEffect } from "react";
import { useApi } from "@/hooks/useApi";
import { Select } from "@/components/ui";

export function DatasetPicker({ value, onChange, allowAll = false, className }: { value: string; onChange: (v: string) => void; allowAll?: boolean; className?: string }) {
  const { data } = useApi<any[]>("/api/datasets");
  const done = (data || []).filter((d) => d.status === "completed");
  useEffect(() => {
    if (!value && !allowAll && done.length) onChange(done[0].id);
  }, [data]);
  return (
    <Select className={className} value={value} onChange={onChange}
      options={[...(allowAll ? [{ value: "", label: "All datasets" }] : []), ...done.map((d) => ({ value: d.id, label: `${d.name} v${d.version} · ${d.stats?.images ?? "?"} img${d.kind !== "synthetic" ? " · real" : ""}` }))]} />
  );
}
