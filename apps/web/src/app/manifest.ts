import type { MetadataRoute } from "next";
import { brand } from "@/config/brand";

// Read at request time: the online standby copy starts at the launcher, so the installed app opens the
// copy on your PC first and only falls back to the online one.
export const dynamic = "force-dynamic";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: `${brand.name.en} · ${brand.name.ar}`,
    short_name: brand.shortName,
    description: "Arabic-first AI sales & service team",
    start_url: process.env.SYNC_ROLE === "standby" ? "/ar/go" : "/ar",
    display: "standalone",
    background_color: "#f3f5f9",
    theme_color: brand.colors.accentLight,
    dir: "rtl",
    lang: "ar",
    // Long-press the app icon: "Open Nida" picks the copy that is up (PC first, then online).
    shortcuts: [
      { name: "افتح النسخة التي تعمل · Open the copy that's up", short_name: "Open", url: "/ar/go", icons: [{ src: "/icons/icon-192.png", sizes: "192x192" }] },
    ],
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
      { src: "/icon.svg", sizes: "any", type: "image/svg+xml" },
    ],
  };
}
