import type { Metadata } from "next";
import { Suspense } from "react";

import { Providers } from "@/components/providers";

import { Onboarding } from "./onboarding";

export const metadata: Metadata = { title: "Set up your business" };

export default function Page() {
  return (
    <Providers>
      <Suspense>
        <Onboarding />
      </Suspense>
    </Providers>
  );
}
