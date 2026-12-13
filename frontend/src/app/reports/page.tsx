import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function ReportsPage() {
  return (
    <RoutePlaceholder
      title="Reports"
      route="/reports"
      endpointHint="GET /api/v1/reports & GET /api/v1/reports/{type}/export"
    />
  );
}
