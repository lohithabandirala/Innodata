import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export const CAPABILITIES = [
  "object_recognition",
  "defect_detection",
  "counting",
  "localization",
  "orientation",
  "spatial_reasoning",
  "comparative_reasoning",
  "multi_step_reasoning",
] as const;

export const CHART_CAPABILITIES = [
  "chart_extremum",
  "chart_value_reading",
  "chart_comparison",
  "chart_counting",
  "chart_ranking",
  "chart_trend",
  "chart_text_reading",
] as const;

export const CHART_CAP_LABEL: Record<string, string> = {
  chart_extremum: "Chart · extremum",
  chart_value_reading: "Chart · value reading",
  chart_comparison: "Chart · comparison",
  chart_counting: "Chart · counting",
  chart_ranking: "Chart · ranking",
  chart_trend: "Chart · trend",
  chart_text_reading: "Chart · text / legend",
};

export const ALL_CAPABILITIES = [...CAPABILITIES, ...CHART_CAPABILITIES];
export const CHART_TYPES = ["bar", "line", "pie"];

export const capLabel = (c?: string | null) => (c ? CAP_LABEL[c] || CHART_CAP_LABEL[c] || c.replace(/_/g, " ") : "—");

export const CAP_LABEL: Record<string, string> = {
  object_recognition: "Recognition",
  defect_detection: "Defect detection",
  counting: "Counting",
  localization: "Localization",
  orientation: "Orientation",
  spatial_reasoning: "Spatial",
  comparative_reasoning: "Comparative",
  multi_step_reasoning: "Multi-step",
};

export const DEFECTS = [
  "scratch", "damaged_pad", "solder_bridge", "solder_contamination", "surface_contamination", "missing_solder",
  "damaged_component_surface", "missing_component", "extra_component", "misplaced_component", "misaligned_component",
  "reversed_polarity", "incorrect_ic_orientation", "rotated_component", "wrong_component",
];
export const PHYSICAL = new Set(DEFECTS.slice(0, 7));

export const human = (s?: string | null) => (s ? s.replace(/_/g, " ") : "—");
export const pct = (v?: number | null, d = 1) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(d)}%`);
export const fmt = (v?: number | null, d = 1) => (v === null || v === undefined ? "—" : v.toFixed(d));
export const fmtDate = (s?: string | null) => (s ? new Date(s.endsWith("Z") || s.includes("+") ? s : s + "Z").toLocaleString() : "—");
export const ans = (v: unknown) => (v === null || v === undefined ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

// restrained categorical palette tuned for dark backgrounds
export const PALETTE = ["#5eead4", "#a78bfa", "#fbbf24", "#60a5fa", "#fb7185", "#34d399", "#f472b6", "#94a3b8", "#fdba74", "#c4b5fd"];
