import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function AuditPage() {
  return (
    <RoutePlaceholder
      title="Audit"
      route="/audit"
      endpointHint="GET /api/v1/audit"
    />
  );
}
