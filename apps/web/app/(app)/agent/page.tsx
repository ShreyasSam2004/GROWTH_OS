import type { Metadata } from "next";
import { Suspense } from "react";

import { Loading } from "@/components/bits";

import { Agent } from "./agent";

export const metadata: Metadata = { title: "AI Growth Agent" };

export default function Page() {
  return (
    <Suspense fallback={<Loading rows={6} />}>
      <Agent />
    </Suspense>
  );
}
