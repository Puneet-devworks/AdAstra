import Link from "next/link";

const ROUTES = [
  "/dashboard",
  "/campaigns",
  "/optimizer",
  "/creatives",
  "/experiments",
  "/guardrails",
  "/audit",
  "/import",
  "/architecture",
];

export default function HomePage() {
  return (
    <main className="mx-auto max-w-3xl p-8 font-sans">
      <h1 className="text-2xl font-semibold">AdAstra Platform Scaffold</h1>
      <p className="mt-2 text-sm text-slate-600">
        Phase B01 frontend placeholder routes. UI implementation will be built in a subsequent phase.
      </p>
      <ul className="mt-4 grid grid-cols-2 gap-2 text-sm">
        {ROUTES.map((route) => (
          <li key={route}>
            <Link href={route} className="text-blue-600 underline">
              {route}
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}
