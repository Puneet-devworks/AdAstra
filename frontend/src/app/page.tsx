import Link from "next/link";

const PRIMARY_NAV = [
  { label: "Overview", href: "/dashboard" },
  { label: "Campaigns", href: "/campaigns" },
  { label: "AI Optimizer", href: "/optimizer" },
  { label: "Creative Intelligence", href: "/creatives" },
  { label: "Experiments", href: "/experiments" },
  { label: "Reports", href: "/reports" },
  { label: "Settings", href: "/settings" },
];

export default function HomePage() {
  return (
    <main className="mx-auto max-w-3xl p-8 font-sans">
      <h1 className="text-2xl font-semibold">AdAstra Platform Scaffold</h1>
      <p className="mt-2 text-sm text-slate-600">
        Phase B01-R frontend placeholder navigation. UI implementation will follow in a dedicated phase.
      </p>
      <ul className="mt-4 grid grid-cols-2 gap-2 text-sm">
        {PRIMARY_NAV.map((item) => (
          <li key={item.href}>
            <Link href={item.href} className="text-blue-600 underline">
              {item.label} ({item.href})
            </Link>
          </li>
        ))}
      </ul>
      <div className="mt-6 border-t pt-4 text-xs text-slate-500">
        Technical Reference:{" "}
        <Link href="/architecture" className="text-blue-600 underline">
          /architecture
        </Link>
      </div>
    </main>
  );
}
