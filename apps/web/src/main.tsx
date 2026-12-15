import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import Home from "./pages/Home";
import Course from "./pages/Course";
import Build from "./pages/Build";
import Qc from "./pages/Qc";
import Derive from "./pages/Derive";
import CalibrationPage from "./pages/CalibrationPage";
import Evidence from "./pages/Evidence";
import Share from "./pages/Share";
import Handoff from "./pages/Handoff";
import Stage from "./pages/Stage";
import Chat from "./pages/Chat";
import Terms from "./pages/Terms";
import Reviews from "./pages/Reviews";
import Report from "./pages/Report";
import Shell from "./components/Shell";
import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => undefined);
  });
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<Shell />}>
            <Route path="/" element={<Home />} />
            <Route path="/courses/:courseId/build" element={<Build />} />
            <Route path="/courses/:courseId" element={<Course />} />
            <Route path="/courses/:courseId/chat" element={<Chat />} />
            <Route path="/courses/:courseId/qc" element={<Qc />} />
            <Route path="/courses/:courseId/derive" element={<Derive />} />
            <Route path="/courses/:courseId/calibration" element={<CalibrationPage />} />
            <Route path="/courses/:courseId/terms" element={<Terms />} />
            <Route path="/courses/:courseId/reviews" element={<Reviews />} />
            <Route path="/courses/:courseId/report" element={<Report />} />
            <Route path="/courses/:courseId/evidence/:evidenceId" element={<Evidence />} />
          </Route>
          <Route path="/courses/:courseId/stage/:stageId" element={<Stage />} />
          <Route path="/share/:token" element={<Share />} />
          <Route path="/handoff/:token" element={<Handoff />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>,
);
