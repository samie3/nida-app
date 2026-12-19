import {
  Building2,
  GraduationCap,
  HeartPulse,
  Hospital,
  Plane,
  ShoppingBag,
  Stethoscope,
  UtensilsCrossed,
  type LucideIcon,
} from "lucide-react";

/** Sector keys match the API's sector templates (services/api/app/sector_templates.py). */
export const SITE_SECTORS = ["clinic", "hospital", "college", "travel", "real_estate", "ecommerce", "restaurant"] as const;
export type SiteSector = (typeof SITE_SECTORS)[number];
export const ALL_SECTORS = [...SITE_SECTORS, "general"] as const;

export const SECTOR_ICONS: Record<string, LucideIcon> = {
  clinic: Stethoscope,
  hospital: Hospital,
  college: GraduationCap,
  travel: Plane,
  real_estate: Building2,
  ecommerce: ShoppingBag,
  restaurant: UtensilsCrossed,
  general: HeartPulse,
};

/** URL slug for a sector page (real_estate -> real-estate). */
export const sectorSlug = (key: string) => key.replace(/_/g, "-");
export const sectorFromSlug = (slug: string) => {
  const key = slug.replace(/-/g, "_");
  return (SITE_SECTORS as readonly string[]).includes(key) ? (key as SiteSector) : null;
};
