import Link from "next/link";

export default function SettingsPage() {
  return (
    <main className="mx-auto max-w-3xl p-8 font-sans">
      <div className="rounded border border-slate-200 p-6">
        <p className="text-xs font-mono text-slate-500">/settings</p>
        <h1 className="mt-1 text-2xl font-semibold">Settings</h1>
        <ul className="mt-4 space-y-2 text-sm">
          <li>
            <Link href="/settings/guardrails" className="text-blue-600 underline">
              Guardrails
            </Link>
          </li>
          <li>
            <Link href="/settings/data-sources" className="text-blue-600 underline">
              Data Sources
            </Link>
          </li>
          <li>
            <Link href="/settings/ai" className="text-blue-600 underline">
              AI Configuration
            </Link>
          </li>
        </ul>
      </div>
    </main>
  );
}
