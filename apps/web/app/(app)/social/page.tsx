import type { Metadata } from "next";
import { Suspense } from "react";

import { Social } from "./social";

export const metadata: Metadata = { title: "Facebook & Instagram" };

export default function Page() {
  return (
    <Suspense>
      <Social />
    </Suspense>
  );
}
