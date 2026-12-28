import type { Metadata } from "next";

import { Disclosure } from "@/components/disclosure";
import { PublicFrame } from "@/components/public/frame";
import { Offer } from "@/components/public/offer";
import { publicData, type PublicPage } from "@/lib/server";

type Props = PageProps<"/p/[org]/[slug]">;

async function load({ params, searchParams }: Props) {
  const { org, slug } = await params;
  const { c } = await searchParams;
  return { page: await publicData<PublicPage>(`/pages/${encodeURIComponent(org)}/${encodeURIComponent(slug)}`), campaign: typeof c === "string" ? c.slice(0, 40) : undefined, path: `/p/${org}/${slug}` };
}

export async function generateMetadata(props: Props): Promise<Metadata> {
  const { page, path } = await load(props);
  const description = page.content.meta_description || page.content.subheadline;
  return {
    title: { absolute: `${page.title} | ${page.org.name}` },
    description,
    alternates: { canonical: path },
    robots: page.org.demo ? { index: false, follow: false } : undefined,
    openGraph: { title: page.title, description, siteName: page.org.name, locale: page.language === "ta" ? "ta_IN" : "en_IN", url: path },
  };
}

export default async function Page(props: Props) {
  const { page, campaign } = await load(props);
  const { content: c, org } = page;
  const ta = page.language === "ta";
  return (
    <PublicFrame org={org} ta={ta} campaign={campaign}>
      <Offer org={org} cta={c.cta} consent={page.consent} estimator={page.estimator} ta={ta} campaign={campaign}>
        <h1 className={ta ? "text-3xl leading-snug font-semibold sm:text-4xl sm:leading-snug" : "text-4xl leading-[1.08] font-semibold tracking-[-0.03em] sm:text-5xl"}>{c.headline}</h1>
        {c.subheadline && <p className="mt-5 max-w-[52ch] text-lg text-muted-foreground">{c.subheadline}</p>}
        <div className="mt-10 space-y-8">
          {c.sections?.map((s) => (
            <section key={s.heading}>
              <h2 className="text-lg font-semibold">{s.heading}</h2>
              <p className="mt-1.5 max-w-[62ch] leading-relaxed whitespace-pre-line text-muted-foreground">{s.body}</p>
            </section>
          ))}
        </div>
      </Offer>
      {!!c.faqs?.length && (
        <section className="mx-auto max-w-3xl px-5 py-16 sm:px-8">
          <h2 className="text-2xl font-semibold tracking-tight">{ta ? "அடிக்கடி கேட்கப்படும் கேள்விகள்" : "Common questions"}</h2>
          <div className="mt-5 divide-y rounded-xl border">
            {c.faqs.map((f) => (
              <Disclosure key={f.question} summary={f.question}>
                <p className="text-sm leading-relaxed text-muted-foreground">{f.answer}</p>
              </Disclosure>
            ))}
          </div>
        </section>
      )}
    </PublicFrame>
  );
}
