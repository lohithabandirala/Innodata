import { Navigate, Route, Routes } from "react-router-dom";
import AppLayout from "@/layouts/AppLayout";
import Overview from "@/pages/Overview";
import DatasetStudio from "@/pages/DatasetStudio";
import DatasetExplorer from "@/pages/DatasetExplorer";
import EvaluationLab from "@/pages/EvaluationLab";
import Leaderboard from "@/pages/Leaderboard";
import Analysis from "@/pages/Analysis";
import Experiments from "@/pages/Experiments";
import Report from "@/pages/Report";
import Review from "@/pages/Review";

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route path="/" element={<Navigate to="/studio" replace />} />
        <Route path="/overview" element={<Overview />} />
        <Route path="/studio" element={<DatasetStudio />} />
        <Route path="/explorer" element={<DatasetExplorer />} />
        <Route path="/lab" element={<EvaluationLab />} />
        <Route path="/leaderboard" element={<Leaderboard />} />
        <Route path="/analysis" element={<Analysis />} />
        <Route path="/experiments" element={<Experiments />} />
        <Route path="/experiments/:runId" element={<Experiments />} />
        <Route path="/report" element={<Report />} />
        <Route path="/review" element={<Review />} />
      </Route>
    </Routes>
  );
}
