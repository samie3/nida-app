"use client";
import * as React from "react";
import { ROLE_RANK, type Me, type Role } from "@/lib/api";
import { safeTimeZone } from "@/lib/timezone";

export const MeContext = React.createContext<Me | null>(null);

export function useMe(): Me {
  const me = React.useContext(MeContext);
  if (!me) throw new Error("useMe must be used inside the app shell");
  return me;
}

/** True when the signed-in user has at least `role`. UI hint only; the API enforces it. */
export function useCan(role: Role): boolean {
  const me = useMe();
  return ROLE_RANK[me.user.role] >= ROLE_RANK[role];
}

/** The company's time zone (Riyadh outside the app shell or when none is saved). Safe to call anywhere. */
export function useOrgTimeZone(): string {
  const me = React.useContext(MeContext);
  return safeTimeZone(me?.org.timezone);
}
