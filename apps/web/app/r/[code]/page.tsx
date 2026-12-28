import type { Metadata } from "next";

import { PublicFrame } from "@/components/public/frame";
import { Offer } from "@/components/public/offer";
import { publicData, type PublicReferral } from "@/lib/server";

type Props = PageProps<"/r/[code]">;
const load = async ({ params }: Props) => publicData<PublicReferral>(`/referral/${encodeURIComponent((await params).code)}`);

export async function generateMetadata(props: Props): Promise<Metadata> {
  const { org, content } = await load(props);
  return { title: { absolute: `${content.headline} | ${org.name}` }, description: content.message.slice(0, 160), robots: { index: false } };
}

export default async function Page(props: Props) {
  const { org, content, referrer, consent } = await load(props);
  return (
    <PublicFrame org={org}>
      <Offer org={org} cta="Send my enquiry" consent={consent} estimator={null} referral={(await props.params).code}>
        {referrer && <p className="mb-3 font-medium text-primary">{referrer} thought you might like this</p>}
        <h1 className="text-4xl leading-[1.08] font-semibold tracking-[-0.03em] sm:text-5xl">{content.headline}</h1>
        <p className="mt-5 max-w-[52ch] text-lg whitespace-pre-line text-muted-foreground">{content.message}</p>
        {content.friend_reward && (
          <p className="mt-8 max-w-[52ch] rounded-xl bg-accent px-5 py-4">
            <span className="block text-sm text-muted-foreground">You get</span>
            <span className="font-semibold">{content.friend_reward}</span>
          </p>
        )}
        <p className="mt-6 max-w-[60ch] text-sm text-muted-foreground">{content.terms}</p>
      </Offer>
    </PublicFrame>
  );
}
