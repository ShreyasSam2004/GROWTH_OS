"use client";

import { createContext, useContext } from "react";

import type { Me, Org, Settings } from "@/lib/types";

type AppState = { me: Me; org: Org; settings: Settings; can: (permission: string) => boolean; now: string; demo: boolean };

export const AppContext = createContext<AppState | null>(null);

export function useApp() {
  const v = useContext(AppContext);
  if (!v) throw new Error("useApp needs the app shell");
  return v;
}
