import { Logo } from "@/components/logo";
import { Providers } from "@/components/providers";

const STEPS = [
  ["You set the goal and the budget", "“Find new residential and commercial customers in Chennai. My budget is ₹20,000 a month.”"],
  ["The agent does the groundwork", "It researches your market, finds matching businesses with evidence, and drafts emails, ads and pages."],
  ["Nothing goes out without you", "You see the exact message, audience and cost, then approve or decline it."],
  ["It follows up and reports back", "Enquiries are answered, visits are booked, and spend is measured against real sales."],
];

export default function AuthLayout({ children }: LayoutProps<"/">) {
  return (
    <Providers>
      <div className="grid min-h-dvh lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <main className="flex flex-col px-6 py-8 sm:px-12">
          <Logo />
          <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center py-10">{children}</div>
        </main>
        <aside className="hidden flex-col justify-center bg-primary px-16 text-primary-foreground lg:flex">
          <p className="max-w-[18ch] font-heading text-[2.6rem] leading-[1.08] font-semibold tracking-[-0.03em]">A growth department that works to your budget.</p>
          <ol className="mt-12 max-w-md space-y-6">
            {STEPS.map(([title, text]) => (
              <li key={title} className="border-l-2 border-primary-foreground/25 pl-5">
                <p className="font-medium">{title}</p>
                <p className="mt-1 text-sm text-primary-foreground/75">{text}</p>
              </li>
            ))}
          </ol>
        </aside>
      </div>
    </Providers>
  );
}
