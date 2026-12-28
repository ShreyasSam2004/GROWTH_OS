import type { Metadata } from "next";
import { Suspense } from "react";

import { Loading } from "@/components/bits";

import { SettingsView } from "./settings";

export const metadata: Metadata = { title: "Settings" };

export default function Page() {
  return (
    <Suspense fallback={<Loading rows={8} />}>
      <SettingsView />
    </Suspense>
  );
}
