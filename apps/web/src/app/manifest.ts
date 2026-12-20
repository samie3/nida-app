import type { MetadataRoute } from "next";
import { brand } from "@/config/brand";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: `${brand.name.en} · ${brand.name.ar}`,
    short_name: brand.shortName,
    description: "Arabic-first AI sales & service team",
    start_url: "/ar",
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
