import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function ExperimentsPage() {
  return (
    <RoutePlaceholder
      title="Experiments"
      route="/experiments"
      endpointHint="GET /api/v1/experiments"
    />
  );
}
