import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function SettingsGuardrailsPage() {
  return (
    <RoutePlaceholder
      title="Settings – Guardrails"
      route="/settings/guardrails"
      endpointHint="GET /api/v1/guardrails & PATCH /api/v1/guardrails/{id}"
    />
  );
}
