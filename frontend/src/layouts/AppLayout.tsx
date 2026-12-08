import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useEffect, useState } from "react";
import { Activity, BarChart3, Beaker, ClipboardCheck, Cpu, Database, FileText, FlaskConical, KeyRound, LayoutDashboard, Menu, Moon, Sun, Trophy, X } from "lucide-react";
import { useTheme } from "@/hooks/useTheme";
import { api, inspectorToken } from "@/services/api";
import { cn } from "@/lib/utils";

const NAV = [
  { to: "/", label: "Research Overview", icon: LayoutDashboard, end: true },
  { to: "/studio", label: "Dataset Studio", icon: FlaskConical },
  { to: "/explorer", label: "Dataset Explorer", icon: Database },
  { to: "/lab", label: "Evaluation Lab", icon: Beaker },
  { to: "/leaderboard", label: "Leaderboard", icon: Trophy },
  { to: "/analysis", label: "Research Analysis", icon: BarChart3 },
  { to: "/experiments", label: "Experiments", icon: Activity },
  { to: "/report", label: "Research Report", icon: FileText },
  { to: "/review", label: "Human QA Review", icon: ClipboardCheck },
];

export default function AppLayout() {
  const { theme, toggle } = useTheme();
  const [health, setHealth] = useState<any>(null);
  const [tok, setTok] = useState(inspectorToken.get());
  const [open, setOpen] = useState(false);
  const location = useLocation();
  useEffect(() => { setOpen(false); }, [location.pathname]);
  useEffect(() => {
    api.get("/api/health").then(setHealth).catch(() => setHealth({ status: "down" }));
  }, []);
  return (
    <div className="flex min-h-screen">
      {/* mobile top bar */}
      <header className="fixed inset-x-0 top-0 z-30 flex h-14 items-center gap-3 border-b border-slate-200 bg-white/90 px-4 backdrop-blur lg:hidden dark:border-ink-700 dark:bg-ink-900/90">
        <button onClick={() => setOpen(true)} className="rounded-md p-2 hover:bg-slate-100 dark:hover:bg-ink-800" aria-label="Open menu"><Menu className="h-5 w-5" /></button>
        <Cpu className="h-4 w-4 text-teal-600 dark:text-signal" />
        <span className="truncate text-sm font-semibold tracking-tight text-slate-900 dark:text-white">BoardSight-Bench</span>
      </header>
      {open && <div className="fixed inset-0 z-40 bg-black/40 lg:hidden" onClick={() => setOpen(false)} />}
      <aside className={cn("fixed inset-y-0 left-0 z-50 flex h-screen w-64 max-w-[85vw] shrink-0 flex-col overflow-y-auto border-r border-slate-200 bg-white transition-transform duration-200 dark:border-ink-700 dark:bg-ink-900 lg:sticky lg:top-0 lg:w-60 lg:translate-x-0 lg:bg-white/70 lg:backdrop-blur lg:dark:bg-ink-900/80",
        open ? "translate-x-0" : "-translate-x-full")}>
        <div className="px-5 pb-4 pt-5">
          <div className="flex items-center gap-2.5">
            <div className="grid h-8 w-8 place-items-center rounded-lg border border-signal/40 bg-signal/10"><Cpu className="h-4 w-4 text-teal-600 dark:text-signal" /></div>
            <div>
              <div className="text-sm font-semibold tracking-tight text-slate-900 dark:text-white">BoardSight-Bench</div>
              <div className="num text-[10px] uppercase tracking-widest text-slate-500">visual intelligence lab</div>
            </div>
            <button onClick={() => setOpen(false)} className="ml-auto rounded p-1.5 hover:bg-slate-100 lg:hidden dark:hover:bg-ink-800" aria-label="Close menu"><X className="h-4 w-4" /></button>
          </div>
        </div>
        <nav className="flex-1 space-y-0.5 px-3">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end}
              className={({ isActive }) => cn("flex items-center gap-2.5 rounded-md px-3 py-2 text-[13px] transition",
                isActive ? "bg-signal/10 font-medium text-teal-700 dark:text-signal" : "text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-ink-800 dark:hover:text-slate-200")}>
              <n.icon className="h-4 w-4" />
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="space-y-3 border-t border-slate-200 p-4 dark:border-ink-700">
          <div>
            <div className="label mb-1 flex items-center gap-1"><KeyRound className="h-3 w-3" /> Inspector token</div>
            <input className="input text-xs" type="password" placeholder={health?.inspector_token_required ? "required for ground truth" : "not required (dev)"} value={tok}
              onChange={(e) => { setTok(e.target.value); inspectorToken.set(e.target.value); }} />
          </div>
          <div className="flex items-center justify-between text-[11px] text-slate-500">
            <span className="flex items-center gap-1.5">
              <span className={cn("h-1.5 w-1.5 rounded-full", health?.status === "ok" ? "bg-emerald-400" : "bg-rose-400")} />
              API {health?.status === "ok" ? `v${health.generator_version}` : "offline"}
            </span>
            <button onClick={toggle} className="rounded p-1 hover:bg-slate-100 dark:hover:bg-ink-800" title="Toggle theme">
              {theme === "dark" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
            </button>
          </div>
        </div>
      </aside>
      <main className="min-w-0 flex-1">
        <div className="mx-auto max-w-[1400px] px-4 pb-7 pt-20 sm:px-6 lg:px-8 lg:pt-7">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
