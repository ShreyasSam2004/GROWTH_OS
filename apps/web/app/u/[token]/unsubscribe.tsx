"use client";

import { useState } from "react";

import { Failed } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { api, type ApiError } from "@/lib/api";

export function Unsubscribe({ token, org, address }: { token: string; org: string; address: string }) {
  const [state, setState] = useState<"idle" | "busy" | "done">("idle");
  const [error, setError] = useState<ApiError | null>(null);
  if (state === "done")
    return (
      <div role="status">
        <h1 className="text-2xl font-semibold tracking-tight">You are unsubscribed</h1>
        <p className="mt-2 text-muted-foreground">
          {org} will not send marketing email to {address} again. You can close this page.
        </p>
      </div>
    );
  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Stop emails from {org}?</h1>
      <p className="mt-2 text-muted-foreground">They will no longer be able to send marketing email to {address}.</p>
      {error && (
        <div className="mt-4">
          <Failed error={error} />
        </div>
      )}
      <Button
        className="mt-6"
        size="lg"
        disabled={state === "busy"}
        onClick={async () => {
          setState("busy");
          setError(null);
          try {
            await api(`/public/unsubscribe/${encodeURIComponent(token)}`, { method: "POST" });
            setState("done");
          } catch (e) {
            setError(e as ApiError);
            setState("idle");
          }
        }}
      >
        Unsubscribe
      </Button>
    </div>
  );
}
