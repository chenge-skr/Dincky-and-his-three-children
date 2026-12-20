import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useParams } from "react-router-dom";
import Home from "./pages/Home";
import Course from "./pages/Course";
import Analytics from "./pages/Analytics";
import Build from "./pages/Build";
import Evidence from "./pages/Evidence";
import Share from "./pages/Share";
import Handoff from "./pages/Handoff";
import Stage from "./pages/Stage";
import Reviews from "./pages/Reviews";
import Report from "./pages/Report";
import Shell from "./components/Shell";
import Settings from "./pages/Settings";
import Feedback from "./pages/Feedback";
import { PrefsProvider } from "./prefs";
import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

function LegacyCourseRedirect() {
  const { courseId } = useParams();
  return <Navigate to={courseId ? `/courses/${courseId}` : "/"} replace />;
}

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => undefined);
  });
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <PrefsProvider>
        <BrowserRouter>
        <Routes>
          <Route element={<Shell />}>
            <Route path="/" element={<Home />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/feedback" element={<Feedback />} />
            <Route path="/courses/:courseId/build" element={<Build />} />
            <Route path="/courses/:courseId/analytics" element={<Analytics />} />
            <Route path="/courses/:courseId" element={<Course />} />
            <Route path="/courses/:courseId/reviews" element={<Reviews />} />
            <Route path="/courses/:courseId/report" element={<Report />} />
            <Route path="/courses/:courseId/evidence/:evidenceId" element={<Evidence />} />
          </Route>
          <Route path="/courses/:courseId/chat" element={<LegacyCourseRedirect />} />
          <Route path="/courses/:courseId/qc" element={<LegacyCourseRedirect />} />
          <Route path="/courses/:courseId/derive" element={<LegacyCourseRedirect />} />
          <Route path="/courses/:courseId/calibration" element={<LegacyCourseRedirect />} />
          <Route path="/courses/:courseId/terms" element={<LegacyCourseRedirect />} />
          <Route path="/courses/:courseId/stage/:stageId" element={<Stage />} />
          <Route path="/share/:token" element={<Share />} />
          <Route path="/handoff/:token" element={<Handoff />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        </BrowserRouter>
      </PrefsProvider>
    </QueryClientProvider>
  </React.StrictMode>,
);
