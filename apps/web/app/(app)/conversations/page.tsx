import type { Metadata } from "next";
import { Suspense } from "react";

import { Loading } from "@/components/bits";

import { Conversations } from "./conversations";

export const metadata: Metadata = { title: "Conversations" };

export default function Page() {
  return (
    <Suspense fallback={<Loading rows={6} />}>
      <Conversations />
    </Suspense>
  );
}
