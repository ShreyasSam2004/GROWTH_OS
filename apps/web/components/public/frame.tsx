import Script from "next/script";
import type { ReactNode } from "react";

import type { PublicOrg } from "@/lib/server";

/** The frame around every page a business publishes to its own customers. */
export function PublicFrame({ org, children, ta, campaign }: { org: PublicOrg; children: ReactNode; ta?: boolean; campaign?: string }) {
  return (
    <div lang={ta ? "ta" : "en"} className="flex min-h-dvh flex-col bg-card">
      {org.demo && <p className="bg-secondary px-5 py-2 text-center text-xs text-muted-foreground">Demo page. This is not a real offer, and enquiries go to a demo workspace.</p>}
      <header className="mx-auto w-full max-w-6xl px-5 py-5 sm:px-8">
        <p className="font-heading text-lg font-semibold tracking-tight">{org.name}</p>
      </header>
      <main className="flex-1">{children}</main>
      <footer className="border-t">
        <p className="mx-auto max-w-6xl px-5 py-6 text-xs text-muted-foreground sm:px-8">
          {ta ? `${org.name} உங்கள் விவரங்களை இந்த விசாரணைக்கு மட்டுமே பயன்படுத்தும். அவற்றை நீக்க எப்போது வேண்டுமானாலும் கேட்கலாம்.` : `${org.name} uses your details only to deal with your enquiry. You can ask for them to be deleted at any time.`}
        </p>
      </footer>
      <Script src="/embed.js" data-key={org.widget_key} data-language={ta ? "ta" : "en"} data-campaign={campaign} strategy="afterInteractive" />
    </div>
  );
}
