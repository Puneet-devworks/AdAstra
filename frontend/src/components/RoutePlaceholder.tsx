import Link from "next/link";

interface RoutePlaceholderProps {
  title: string;
  route: string;
  endpointHint: string;
}

export function RoutePlaceholder({ title, route, endpointHint }: RoutePlaceholderProps) {
  return (
    <main className="mx-auto max-w-3xl p-8 font-sans">
      <div className="rounded border border-slate-200 p-6">
        <p className="text-xs font-mono text-slate-500">{route}</p>
        <h1 className="mt-1 text-2xl font-semibold">{title}</h1>
        <p className="mt-2 text-sm text-slate-600">
          Placeholder route for Phase B01 scaffolding. Backend contract: <code>{endpointHint}</code>
        </p>
        <div className="mt-4">
          <Link href="/" className="text-sm text-blue-600 underline">
            Back to index
          </Link>
        </div>
      </div>
    </main>
  );
}
