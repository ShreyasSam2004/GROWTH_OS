import type { Metadata } from "next";
import { Suspense } from "react";

import { Loading } from "@/components/bits";

import { Crm } from "./crm";

export const metadata: Metadata = { title: "CRM" };

export default function Page() {
  return (
    <Suspense fallback={<Loading rows={8} />}>
      <Crm />
    </Suspense>
  );
}
