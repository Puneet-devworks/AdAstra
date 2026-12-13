import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function GuardrailsPage() {
  return (
    <RoutePlaceholder
      title="Guardrails"
      route="/guardrails"
      endpointHint="GET /api/v1/guardrails"
    />
  );
}
