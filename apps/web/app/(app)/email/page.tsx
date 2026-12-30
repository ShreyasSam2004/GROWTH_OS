import type { Metadata } from "next";

import { EmailMarketing } from "./email";

export const metadata: Metadata = { title: "Email marketing" };

export default function Page() {
  return <EmailMarketing />;
}
