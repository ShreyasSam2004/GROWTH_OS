"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Failed, Field } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAction, api } from "@/lib/api";

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const [confirm, setConfirm] = useState(false);
  const signup = mode === "signup";
  const submit = useAction((body: Record<string, FormDataEntryValue>) => api<{ needs_confirmation?: boolean }>(`/auth/${mode}`, { body }), {
    quiet: true,
    onSuccess: (r) => (r.needs_confirmation ? setConfirm(true) : router.replace("/")),
  });

  if (confirm)
    return (
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Check your email</h1>
        <p className="mt-2 text-muted-foreground">We sent you a link to confirm your address. Open it, then sign in.</p>
        <Button className="mt-6" nativeButton={false} render={<Link href="/login" />}>
          Go to sign in
        </Button>
      </div>
    );

  return (
    <form
      onSubmit={(e: FormEvent<HTMLFormElement>) => {
        e.preventDefault();
        submit.mutate(Object.fromEntries(new FormData(e.currentTarget)));
      }}
    >
      <h1 className="text-2xl font-semibold tracking-tight">{signup ? "Create your account" : "Sign in"}</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        {signup ? "Already have an account? " : "New to GrowthOS? "}
        <Link href={signup ? "/login" : "/signup"} className="font-medium text-primary underline underline-offset-4">
          {signup ? "Sign in" : "Create an account"}
        </Link>
      </p>
      <div className="mt-8 grid gap-4">
        {signup && (
          <Field label="Your name" htmlFor="name">
            <Input id="name" name="name" autoComplete="name" required maxLength={100} />
          </Field>
        )}
        <Field label="Email" htmlFor="email">
          <Input id="email" name="email" type="email" autoComplete="email" required />
        </Field>
        <Field label="Password" htmlFor="password" hint={signup ? "At least 8 characters" : undefined}>
          <Input id="password" name="password" type="password" autoComplete={signup ? "new-password" : "current-password"} required minLength={8} />
        </Field>
        {submit.error && <Failed error={submit.error} />}
        <Button type="submit" size="lg" disabled={submit.isPending}>
          {submit.isPending ? "One moment…" : signup ? "Create account" : "Sign in"}
        </Button>
      </div>
    </form>
  );
}
