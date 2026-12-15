import { useEffect } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

export default function Handoff() {
  const { token } = useParams();
  const navigate = useNavigate();
  const state = useQuery({ queryKey: ["handoff", token], queryFn: () => api.handoff(token!) });

  useEffect(() => {
    if (!state.data) return;
    const { course_id, stage_id } = state.data;
    navigate(
      stage_id ? `/courses/${course_id}/stage/${stage_id}` : `/courses/${course_id}`,
      { replace: true },
    );
  }, [state.data, navigate]);

  if (state.isError) {
    return <p className="p-8 text-center text-sm text-red-500">接力码无效或已过期</p>;
  }
  return <p className="p-8 text-center text-sm text-slate-400">正在接回原位置…</p>;
}
