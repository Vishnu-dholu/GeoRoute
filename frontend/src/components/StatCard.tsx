
interface StatCardProps {
  title: string;
  value: string;
  detail: string;
  icon: string;
}

export default function StatCard({ title, value, detail, icon }: StatCardProps) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-5 transition hover:border-slate-700">
      <div className="flex items-center justify-between">
        <span className="text-xs text-slate-400">{title}</span>
        <span className="text-xl text-blue-400">{icon}</span>
      </div>
      <p className="mt-5 text-2xl font-bold tracking-tight text-white">
        {value}
      </p>
      <p className="mt-2 text-[10px] text-slate-500">{detail}</p>
    </div>
  );
}
