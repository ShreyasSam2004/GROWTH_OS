import type { Metadata, Viewport } from "next";

import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.PUBLIC_WEB_URL ?? "http://localhost:3100"),
  title: { default: "GrowthOS", template: "%s · GrowthOS" },
  description: "Give GrowthOS a goal and a budget. It finds customers, drafts campaigns, follows up and reports what worked.",
};

export const viewport: Viewport = { themeColor: "#f6f8f6" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="min-h-dvh">{children}</body>
    </html>
  );
}
