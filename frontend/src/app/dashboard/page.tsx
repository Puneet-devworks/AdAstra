import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function DashboardPage() {
  return (
    <RoutePlaceholder
      title="Dashboard"
      route="/dashboard"
      endpointHint="GET /api/v1/dashboard/summary"
    />
  );
}
