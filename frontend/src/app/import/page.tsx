import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function ImportPage() {
  return (
    <RoutePlaceholder
      title="Import"
      route="/import"
      endpointHint="POST /api/v1/imports/csv"
    />
  );
}
