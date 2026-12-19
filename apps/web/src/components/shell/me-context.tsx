"use client";
import * as React from "react";
import { ROLE_RANK, type Me, type Role } from "@/lib/api";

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
