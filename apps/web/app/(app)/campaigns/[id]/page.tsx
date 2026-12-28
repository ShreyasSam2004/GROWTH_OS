import type { Metadata } from "next";

import { CampaignView } from "./campaign";

export const metadata: Metadata = { title: "Campaign" };

export default async function Page({ params }: PageProps<"/campaigns/[id]">) {
  const { id } = await params;
  return <CampaignView key={id} id={id} />;
}
