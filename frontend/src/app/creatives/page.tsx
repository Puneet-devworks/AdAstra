import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function CreativesPage() {
  return (
    <RoutePlaceholder
      title="Creatives"
      route="/creatives"
      endpointHint="GET /api/v1/creatives"
    />
  );
}
