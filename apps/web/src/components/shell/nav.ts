import {
  AudioLines,
  Bot,
  Building,
  Building2,
  CalendarDays,
  ChartNoAxesColumn,
  CreditCard,
  HandCoins,
  House,
  Inbox,
  KeyRound,
  LifeBuoy,
  Megaphone,
  MessagesSquare,
  PhoneCall,
  Settings,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Upload,
  Users,
  AtSign,
  Workflow,
  type LucideIcon,
} from "lucide-react";

type Role = "admin" | "owner";

/** One page inside a section (shown as a tab under the page title). */
export type NavPage = {
  key: string;
  href: string;
  icon: LucideIcon;
  minRole?: Role;
  /** Other paths that belong to this page (e.g. the board view of the leads list). */
  alias?: string[];
};

/** One entry in the main navigation. A section with several pages shows them as tabs. */
export type NavSection = {
  key: string;
  icon: LucideIcon;
  pages: NavPage[];
  /** Shown in the bottom bar on phones. */
  mobile?: boolean;
  /** Pinned to the foot of the sidebar (help, owner console). */
  foot?: boolean;
  platformOnly?: boolean;
};

/** One list drives the sidebar, the phone bottom bar and the section tabs. */
export const SECTIONS: NavSection[] = [
  { key: "home", icon: House, mobile: true, pages: [{ key: "home", href: "/", icon: House }] },
  {
    key: "customers",
    icon: Users,
    mobile: true,
    pages: [
      { key: "leads", href: "/leads", icon: Users, alias: ["/pipeline"] },
      { key: "deals", href: "/deals", icon: HandCoins },
      { key: "companies", href: "/companies", icon: Building },
      { key: "calendar", href: "/calendar", icon: CalendarDays },
      { key: "import", href: "/import", icon: Upload },
    ],
  },
  {
    key: "calling",
    icon: PhoneCall,
    mobile: true,
    pages: [
      { key: "calls", href: "/calls", icon: PhoneCall },
      { key: "campaigns", href: "/campaigns", icon: Megaphone },
      { key: "reports", href: "/reports", icon: ChartNoAxesColumn },
    ],
  },
  {
    key: "messages",
    icon: MessagesSquare,
    mobile: true,
    pages: [
      { key: "inbox", href: "/inbox", icon: Inbox },
      { key: "social", href: "/social", icon: AtSign },
    ],
  },
  {
    key: "agent",
    icon: Bot,
    mobile: true,
    pages: [
      { key: "agentStudio", href: "/agent-studio", icon: Bot },
      { key: "voiceStudio", href: "/voice-studio", icon: AudioLines },
      { key: "smart", href: "/smart", icon: Sparkles },
      { key: "automations", href: "/automations", icon: Workflow },
    ],
  },
  {
    key: "setup",
    icon: Settings,
    pages: [
      { key: "workspace", href: "/workspace", icon: Building2 },
      { key: "phones", href: "/phones", icon: Smartphone },
      { key: "integrations", href: "/integrations", icon: KeyRound },
      { key: "settings", href: "/settings", icon: Settings },
      { key: "billing", href: "/billing", icon: CreditCard, minRole: "admin" },
    ],
  },
  { key: "help", icon: LifeBuoy, foot: true, pages: [{ key: "help", href: "/help", icon: LifeBuoy }] },
  { key: "owner", icon: ShieldCheck, foot: true, platformOnly: true, pages: [{ key: "owner", href: "/console", icon: ShieldCheck }] },
];

type MeLike = { user: { role: string; is_platform_owner: boolean } };
const RANK: Record<string, number> = { viewer: 0, agent: 1, admin: 2, owner: 3 };

/** The navigation this user may see (UI hint only: the API checks every request). */
export function navFor(me: MeLike): NavSection[] {
  return SECTIONS.filter((s) => !s.platformOnly || me.user.is_platform_owner)
    .map((s) => ({ ...s, pages: s.pages.filter((p) => !p.minRole || RANK[me.user.role] >= RANK[p.minRole]) }))
    .filter((s) => s.pages.length > 0);
}

function matches(path: string, href: string): boolean {
  return href === "/" ? path === "/" : path === href || path.startsWith(href + "/");
}

export function pageActive(path: string, p: NavPage): boolean {
  return matches(path, p.href) || (p.alias ?? []).some((a) => matches(path, a));
}

/** The section and page the current path belongs to. */
export function locate(sections: NavSection[], path: string): { section?: NavSection; page?: NavPage } {
  for (const s of sections) for (const p of s.pages) if (pageActive(path, p)) return { section: s, page: p };
  return {};
}
