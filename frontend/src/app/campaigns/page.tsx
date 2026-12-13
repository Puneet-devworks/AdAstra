import { RoutePlaceholder } from "@/components/RoutePlaceholder";

export default function CampaignsPage() {
  return (
    <RoutePlaceholder
      title="Campaigns"
      route="/campaigns"
      endpointHint="GET /api/v1/campaigns"
    />
  );
}
