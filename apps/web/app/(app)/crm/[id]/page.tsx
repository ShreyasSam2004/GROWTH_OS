import type { Metadata } from "next";

import { LeadView } from "./lead";

export const metadata: Metadata = { title: "Customer" };

export default async function Page({ params }: PageProps<"/crm/[id]">) {
  const { id } = await params;
  return <LeadView key={id} id={id} />;
}
