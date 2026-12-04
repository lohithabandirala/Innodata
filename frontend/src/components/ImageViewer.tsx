import { useEffect, useRef, useState } from "react";
import { authedImage } from "@/services/api";
import { Chip, Spinner } from "@/components/ui";
import { Minus, Plus, RotateCcw } from "lucide-react";

const CHART_LAYERS = [
  { key: "component_boxes", label: "Element boxes" },
  { key: "defect_boxes", label: "Text boxes" },
];

const LAYERS = [
  { key: "component_boxes", label: "Component boxes" },
  { key: "defect_boxes", label: "Defect boxes" },
  { key: "instance_masks", label: "Instance masks" },
  { key: "defect_masks", label: "Defect masks" },
];

/** Zoomable image with ground-truth overlay layers (overlays are fetched with the inspector header). */
export function ImageViewer({ sampleId, allowOverlay = true, height = 520, highlight, domain }: {
  sampleId: string; allowOverlay?: boolean; height?: number; domain?: string; highlight?: { bbox: number[] | null; norm?: boolean; color?: string; label?: string }[];
}) {
  const [layers, setLayers] = useState<string[]>([]);
  const [src, setSrc] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [off, setOff] = useState({ x: 0, y: 0 });
  const drag = useRef<{ x: number; y: number } | null>(null);
  const [nat, setNat] = useState({ w: 1024, h: 1024 });

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setErr(null);
    const path = layers.length
      ? `/api/samples/${sampleId}/image?kind=overlay&layers=${layers.join(",")}`
      : `/api/samples/${sampleId}/image`;
    authedImage(path)
      .then((u) => alive && setSrc(u))
      .catch((e) => alive && setErr(e.status === 403 ? "Overlays need inspector access (set the token in the sidebar)." : e.message))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [sampleId, layers.join(",")]);

  useEffect(() => {
    setZoom(1);
    setOff({ x: 0, y: 0 });
  }, [sampleId]);

  return (
    <div>
      {allowOverlay && (
        <div className="mb-2 flex flex-wrap items-center gap-1.5">
          <span className="label mr-1">Ground-truth overlay</span>
          {(domain === "chart" ? CHART_LAYERS : LAYERS).map((l) => (
            <Chip key={l.key} active={layers.includes(l.key)} onClick={() => setLayers((s) => (s.includes(l.key) ? s.filter((x) => x !== l.key) : [...s, l.key]))}>
              {l.label}
            </Chip>
          ))}
          {loading && <Spinner />}
        </div>
      )}
      <div
        className="relative overflow-hidden rounded-lg border border-slate-200 bg-ink-950 dark:border-ink-700"
        style={{ height }}
        onWheel={(e) => setZoom((z) => Math.max(1, Math.min(8, z * (e.deltaY < 0 ? 1.15 : 0.87))))}
        onMouseDown={(e) => (drag.current = { x: e.clientX - off.x, y: e.clientY - off.y })}
        onMouseMove={(e) => drag.current && setOff({ x: e.clientX - drag.current.x, y: e.clientY - drag.current.y })}
        onMouseUp={() => (drag.current = null)}
        onMouseLeave={() => (drag.current = null)}
      >
        {src && (
          <div className="absolute inset-0 flex items-center justify-center" style={{ transform: `translate(${off.x}px, ${off.y}px) scale(${zoom})`, transformOrigin: "center" }}>
            <div className="relative h-full" style={{ aspectRatio: `${nat.w} / ${nat.h}` }}>
              <img src={src} draggable={false} onLoad={(e) => setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} className="h-full w-full select-none object-contain" />
              {highlight?.map((h, i) =>
                h.bbox ? (
                  <div
                    key={i}
                    className="pointer-events-none absolute border-2"
                    style={{
                      borderColor: h.color || "#5eead4",
                      left: `${(h.norm ? h.bbox[0] : h.bbox[0] / nat.w) * 100}%`,
                      top: `${(h.norm ? h.bbox[1] : h.bbox[1] / nat.h) * 100}%`,
                      width: `${(h.norm ? h.bbox[2] - h.bbox[0] : (h.bbox[2] - h.bbox[0]) / nat.w) * 100}%`,
                      height: `${(h.norm ? h.bbox[3] - h.bbox[1] : (h.bbox[3] - h.bbox[1]) / nat.h) * 100}%`,
                    }}
                  >
                    {h.label && <span className="absolute -top-4 left-0 whitespace-nowrap rounded bg-black/70 px-1 text-[9px]" style={{ color: h.color }}>{h.label}</span>}
                  </div>
                ) : null
              )}
            </div>
          </div>
        )}
        {err && <div className="absolute inset-x-3 bottom-3 rounded bg-black/70 px-2 py-1 text-xs text-amberx">{err}</div>}
        <div className="absolute right-2 top-2 flex gap-1">
          {[
            { i: <Plus className="h-3.5 w-3.5" />, f: () => setZoom((z) => Math.min(8, z * 1.4)) },
            { i: <Minus className="h-3.5 w-3.5" />, f: () => setZoom((z) => Math.max(1, z / 1.4)) },
            { i: <RotateCcw className="h-3.5 w-3.5" />, f: () => { setZoom(1); setOff({ x: 0, y: 0 }); } },
          ].map((b, k) => (
            <button key={k} onClick={b.f} className="rounded bg-black/60 p-1.5 text-slate-200 hover:bg-black/80">{b.i}</button>
          ))}
          <span className="num rounded bg-black/60 px-1.5 py-1 text-[10px] text-slate-300">{zoom.toFixed(1)}×</span>
        </div>
      </div>
    </div>
  );
}
