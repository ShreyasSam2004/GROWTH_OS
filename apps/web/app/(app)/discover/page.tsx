import type { Metadata } from "next";

import { Discover } from "./discover";

export const metadata: Metadata = { title: "Discover Customers" };

export default function Page() {
  return <Discover />;
}
