import { useOnline } from "../hooks/useOnline";

export default function OfflineBanner() {
  const online = useOnline();
  if (online) return null;
  return (
    <p className="mb-3 rounded-xl bg-amber-50 px-3 py-2 text-[11px] text-amber-700">
      离线中：可查看已缓存的课程、视频与讲义；作答等写入操作需要联网。
    </p>
  );
}
