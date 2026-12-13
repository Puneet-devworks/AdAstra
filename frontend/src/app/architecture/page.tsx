import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function ArchitecturePage() {
  return (
    <RoutePlaceholder
      title="Architecture"
      route="/architecture"
      endpointHint="GET /api/v1/system/capabilities"
    />
  );
}
