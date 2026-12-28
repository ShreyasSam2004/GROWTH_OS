import type { Metadata } from "next";

import { PageEditor } from "./editor";

export const metadata: Metadata = { title: "Page" };

export default async function Page({ params }: PageProps<"/campaigns/pages/[id]">) {
  const { id } = await params;
  return <PageEditor key={id} id={id === "new" ? null : id} />;
}
