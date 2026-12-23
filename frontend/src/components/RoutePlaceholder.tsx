import Link from "next/link";
import { AuthShell } from "@/components/AuthShell";

interface RoutePlaceholderProps {
  title: string;
  route: string;
  endpointHint: string;
}

export function RoutePlaceholder({ title, route, endpointHint }: RoutePlaceholderProps) {
  return (
    <AuthShell>
      <main className="mx-auto max-w-3xl p-8 font-sans">
        <div className="rounded border border-slate-200 bg-white p-6">
          <p className="text-xs font-mono text-slate-500">{route}</p>
          <h1 className="mt-1 text-2xl font-semibold">{title}</h1>
          <p className="mt-2 text-sm text-slate-600">
            Protected workspace route. Backend contract: <code>{endpointHint}</code>
          </p>
          <div className="mt-4">
            <Link href="/dashboard" className="text-sm text-blue-600 underline">
              Overview
            </Link>
          </div>
        </div>
      </main>
    </AuthShell>
  );
}
