
const cardClass = "rounded-xl border border-slate-800 bg-slate-900 p-5 sm:p-6";

interface ComparisonCardProps {
  title: string;
  subtitle: string;
  unit: string;
  firstValue: number;
  secondValue: number;
  format: (v: number) => string;
}

export default function ComparisonCard({
  title,
  subtitle,
  unit,
  firstValue,
  secondValue,
  format,
}: ComparisonCardProps) {
  const max = Math.max(firstValue, secondValue, 0.001);

  return (
    <section className={cardClass}>
      <div className="mb-7 flex items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold">{title}</h3>
          <p className="mt-1 text-xs text-slate-500">{subtitle}</p>
        </div>
        <span className="text-[9px] tracking-widest text-slate-500">
          {unit}
        </span>
      </div>

      <div className="space-y-7">
        {[
          { label: "Dijkstra", value: firstValue, color: "bg-blue-500" },
          { label: "A*", value: secondValue, color: "bg-purple-500" },
        ].map((item) => (
          <div key={item.label}>
            <div className="mb-2 flex justify-between text-xs">
              <span className="text-slate-400">{item.label}</span>
              <strong className="tabular-nums text-white">
                {format(item.value)}
              </strong>
            </div>

            <div className="h-2.5 overflow-hidden rounded-full bg-slate-800">
              <div
                className={`h-full rounded-full transition-all duration-700 ${item.color}`}
                style={{ width: `${(item.value / max) * 100}%` }}
              />
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
