import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function SettingsDataSourcesPage() {
  return (
    <RoutePlaceholder
      title="Settings – Data Sources"
      route="/settings/data-sources"
      endpointHint="POST /api/v1/data-sources/import & GET /api/v1/data-sources/imports"
    />
  );
}
