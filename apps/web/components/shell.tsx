"use client";

import { useQueryClient } from "@tanstack/react-query";
import { BarChart3, Check, ChevronsUpDown, FastForward, Home, Inbox, KeyRound, LogOut, Mail, MapPinned, Megaphone, Menu, Pause, Play, Plug, Plus, Settings2, Share2, Sparkles, Users, type LucideIcon } from "lucide-react";
import { cn } from "cn";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { AppContext } from "@/components/app-context";
import { Failed, Field } from "@/components/bits";
import { Logo } from "@/components/logo";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { api, useAction, useApi } from "@/lib/api";
import { day, words } from "@/lib/format";
import type { Me, Org, Settings } from "@/lib/types";

type Item = { href: string; label: string; icon: LucideIcon; badge?: "approvals" | "conversations" };
const NAV: Item[] = [
  { href: "/", label: "Overview", icon: Home },
  { href: "/agent", label: "AI Growth Agent", icon: Sparkles, badge: "approvals" },
  { href: "/discover", label: "Discover Customers", icon: MapPinned },
  { href: "/crm", label: "CRM", icon: Users },
  { href: "/campaigns", label: "Campaigns", icon: Megaphone },
  { href: "/social", label: "Facebook & Instagram", icon: Share2 },
  { href: "/email", label: "Email marketing", icon: Mail },
  { href: "/conversations", label: "Conversations", icon: Inbox, badge: "conversations" },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
];
const SETUP: Item[] = [
  { href: "/integrations", label: "Integrations", icon: Plug },
  { href: "/settings", label: "Settings", icon: Settings2 },
];

export function Shell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const me = useApi<Me>("/auth/me");
  const org = me.data?.org ?? null;
  const settings = useApi<Settings>(org?.onboarded ? "/settings" : null);
  const signedOut = me.error?.status === 401;
  const setup = me.data && !org?.onboarded;

  useEffect(() => {
    if (signedOut) router.replace("/login");
    else if (setup) router.replace("/onboarding");
  }, [signedOut, setup, router]);

  const failure = me.error && !signedOut ? me.error : settings.error;
  if (failure && !(me.data && settings.data))
    return (
      <div className="mx-auto max-w-lg px-6 py-24">
        <Failed error={failure} retry={() => void (me.error ? me : settings).refetch()} />
      </div>
    );
  if (!me.data || !org?.onboarded || !settings.data) return <ShellSkeleton />;

  const state = { me: me.data, org, settings: settings.data, now: settings.data.now, demo: org.mode === "demo", can: (p: string) => me.data.permissions.includes(p) };
  return (
    <AppContext value={state}>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-md focus:bg-card focus:px-3 focus:py-2 focus:shadow-lg">
        Skip to content
      </a>
      <div className="lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
        <aside className="sticky top-0 hidden h-dvh flex-col border-r bg-card lg:flex">
          <Side />
        </aside>
        <div className="min-w-0">
          <div className="sticky top-0 z-30 flex items-center justify-between border-b bg-card px-4 py-2.5 lg:hidden">
            <Logo />
            <MobileNav />
          </div>
          {state.demo && <DemoBar />}
          {state.settings.org.automation_paused && (
            <p role="status" className="flex items-center gap-2 border-b border-attention-line bg-attention-soft px-4 py-2 text-sm text-attention sm:px-8">
              <Pause className="size-4 shrink-0" aria-hidden />
              Automation is paused. The agent, outreach and follow-ups are stopped. People can still reply and book.
            </p>
          )}
          <main id="main" className="mx-auto max-w-[86rem] px-4 py-7 sm:px-8">
            {children}
          </main>
        </div>
      </div>
    </AppContext>
  );
}

function ShellSkeleton() {
  return (
    <div className="lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]" aria-busy="true" aria-label="Loading your workspace">
      <div className="hidden h-dvh border-r bg-card p-4 lg:block">
        <Logo />
        <div className="mt-8 space-y-2">
          {NAV.map((n) => (
            <Skeleton key={n.href} className="h-8" />
          ))}
        </div>
      </div>
      <div className="space-y-4 p-8">
        <Skeleton className="h-9 w-56" />
        <Skeleton className="h-40" />
        <Skeleton className="h-64" />
      </div>
    </div>
  );
}

function MobileNav() {
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger render={<Button variant="ghost" size="icon" aria-label="Open menu" />}>
        <Menu />
      </SheetTrigger>
      <SheetContent side="left" className="gap-0 p-0">
        <SheetTitle className="sr-only">Menu</SheetTitle>
        <Side onNavigate={() => setOpen(false)} />
      </SheetContent>
    </Sheet>
  );
}

function Side({ onNavigate }: { onNavigate?: () => void }) {
  const counts = useApi<{ approvals: number; conversations: number }>("/counts", { refetchInterval: 15_000 });
  const path = usePathname();
  const link = ({ href, label, icon: Icon, badge }: Item) => {
    const active = href === "/" ? path === "/" : path.startsWith(href);
    const n = badge ? (counts.data?.[badge] ?? 0) : 0;
    return (
      <li key={href}>
        <Link
          href={href}
          onClick={onNavigate}
          aria-current={active ? "page" : undefined}
          className={cn(
            "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
            active ? "bg-accent text-accent-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground",
          )}
        >
          <Icon className="size-4 shrink-0" aria-hidden />
          <span className="flex-1">{label}</span>
          {n > 0 && (
            <span className="min-w-5 rounded-full bg-attention px-1.5 text-center text-xs leading-5 font-semibold text-white tabular-nums">
              {n}
              <span className="sr-only">{badge === "approvals" ? " waiting for approval" : " waiting for a reply"}</span>
            </span>
          )}
        </Link>
      </li>
    );
  };
  return (
    <>
      <div className="px-4 pt-5 pb-4">
        <Logo />
      </div>
      <div className="px-2.5">
        <OrgSwitcher />
      </div>
      <nav aria-label="Main" className="mt-4 flex-1 overflow-y-auto px-2.5">
        <ul className="space-y-0.5">{NAV.map(link)}</ul>
        <ul className="mt-4 space-y-0.5 border-t pt-4">{SETUP.map(link)}</ul>
      </nav>
      <div className="space-y-1 border-t p-2.5">
        <PauseControl />
        <Account />
      </div>
    </>
  );
}

function OrgSwitcher() {
  const me = useApi<Me>("/auth/me");
  const router = useRouter();
  const client = useQueryClient();
  const switchTo = useAction((o: Org) => api(`/orgs/${o.id}/switch`, { method: "POST" }), {
    only: [],
    onSuccess: () => {
      client.clear(); // nothing from one business may linger on another's screen
      window.location.assign("/");
    },
  });
  const org = me.data?.org;
  if (!org || !me.data) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className="flex w-full items-center gap-2 rounded-lg border px-2.5 py-2 text-left outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50">
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-semibold">{org.name}</span>
          <span className="block text-xs text-muted-foreground">{org.mode === "demo" ? "Demo workspace" : "Live workspace"}</span>
        </span>
        <ChevronsUpDown className="size-4 text-muted-foreground" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="min-w-56">
        <DropdownMenuGroup>
          <DropdownMenuLabel>Your businesses</DropdownMenuLabel>
          {me.data.orgs.map((o) => (
            <DropdownMenuItem key={o.id} onClick={() => o.id !== org.id && switchTo.mutate(o)}>
              <span className="flex-1 truncate">{o.name}</span>
              <span className="text-xs text-muted-foreground">{o.mode === "demo" ? "Demo" : "Live"}</span>
              <Check className={cn("size-4", o.id !== org.id && "invisible")} aria-hidden />
            </DropdownMenuItem>
          ))}
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => router.push("/onboarding?new=1")}>
          <Plus aria-hidden />
          Add a business
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function PauseControl() {
  const settings = useApi<Settings>("/settings");
  const me = useApi<Me>("/auth/me");
  const [asking, setAsking] = useState(false);
  const paused = settings.data?.org.automation_paused ?? false;
  const set = useAction((v: boolean) => api("/automation", { body: { paused: v } }), { success: (_, v) => (v ? "Automation paused" : "Automation is running again"), onSuccess: () => setAsking(false) });
  if (!me.data?.permissions.includes("campaigns")) return null;
  return (
    <>
      <Button variant={paused ? "default" : "ghost"} className="w-full justify-start gap-2.5 px-2.5" disabled={set.isPending} onClick={() => (paused ? set.mutate(false) : setAsking(true))}>
        {paused ? <Play aria-hidden /> : <Pause aria-hidden />}
        {paused ? "Resume automation" : "Pause automation"}
      </Button>
      <Dialog open={asking} onOpenChange={setAsking}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Pause all automation?</DialogTitle>
            <DialogDescription>
              The agent stops, nothing new launches, and scheduled emails and follow-ups wait. Ads that are already live keep running with Google and Meta: pause those from Campaigns.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>Keep running</DialogClose>
            <Button onClick={() => set.mutate(true)} disabled={set.isPending}>
              Pause automation
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function Account() {
  const me = useApi<Me>("/auth/me");
  const client = useQueryClient();
  const logout = useAction(() => api("/auth/logout", { method: "POST" }), {
    only: [],
    onSuccess: () => {
      client.clear();
      window.location.assign("/login");
    },
  });
  const [changing, setChanging] = useState(false);
  const password = useAction((b: { current: string; new: string }) => api("/auth/password", { body: b }), { only: [], success: "Password changed. Other devices are signed out.", onSuccess: () => setChanging(false) });
  if (!me.data) return null;
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50">
          <span className="grid size-7 shrink-0 place-items-center rounded-full bg-accent text-xs font-semibold text-accent-foreground" aria-hidden>
            {me.data.user.name.charAt(0).toUpperCase()}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate font-medium">{me.data.user.name}</span>
            <span className="block truncate text-xs text-muted-foreground">{words(me.data.org?.role ?? "")}</span>
          </span>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" side="top" className="min-w-52">
          <DropdownMenuGroup>
            <DropdownMenuLabel className="truncate">{me.data.user.email}</DropdownMenuLabel>
            <DropdownMenuItem onClick={() => setChanging(true)}>
              <KeyRound aria-hidden />
              Change password
            </DropdownMenuItem>
            <DropdownMenuItem onClick={() => logout.mutate()}>
              <LogOut aria-hidden />
              Sign out
            </DropdownMenuItem>
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={changing} onOpenChange={setChanging}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Change password</DialogTitle>
            <DialogDescription>You stay signed in here. Every other device is signed out.</DialogDescription>
          </DialogHeader>
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              password.mutate({ current: String(f.get("current")), new: String(f.get("new")) });
            }}
          >
            <Field label="Current password" htmlFor="pw-current">
              <Input id="pw-current" name="current" type="password" autoComplete="current-password" required maxLength={128} />
            </Field>
            <Field label="New password" htmlFor="pw-new" hint="At least 8 characters">
              <Input id="pw-new" name="new" type="password" autoComplete="new-password" required minLength={8} maxLength={128} />
            </Field>
            <DialogFooter>
              <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
              <Button type="submit" disabled={password.isPending}>
                Change password
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}

function DemoBar() {
  const settings = useApi<Settings>("/settings");
  const me = useApi<Me>("/auth/me");
  const advance = useAction(() => api<{ now: string }>("/demo/advance", { method: "POST" }), { success: (r) => `It is now ${day(r.now)}. Replies, enquiries and ad results have moved on.` });
  if (!settings.data) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-dashed border-input bg-secondary px-4 py-2 text-sm sm:px-8">
      <p>
        <span className="font-semibold">Demo data.</span> <span className="text-muted-foreground">Every business, customer and result here is made up. Nothing is sent and no money is spent.</span>
      </p>
      <div className="flex items-center gap-3">
        <span className="text-muted-foreground tabular-nums">Demo date: {day(settings.data.now)}</span>
        {me.data?.permissions.includes("agent") && (
          <Button size="sm" variant="outline" onClick={() => advance.mutate()} disabled={advance.isPending}>
            <FastForward aria-hidden />
            {advance.isPending ? "Simulating…" : "Skip to next day"}
          </Button>
        )}
      </div>
    </div>
  );
}
