import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function OptimizerPage() {
  return (
    <RoutePlaceholder
      title="Optimizer"
      route="/optimizer"
      endpointHint="POST /api/v1/optimizer/run"
    />
  );
}
