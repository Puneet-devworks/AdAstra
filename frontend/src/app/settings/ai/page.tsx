import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function SettingsAiPage() {
  return (
    <RoutePlaceholder
      title="Settings – AI Configuration"
      route="/settings/ai"
      endpointHint="GET /api/v1/system/providers & GET /api/v1/system/capabilities"
    />
  );
}
