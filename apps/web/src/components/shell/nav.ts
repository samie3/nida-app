import {
  Bot,
  Building,
  Building2,
  HandCoins,
  KanbanSquare,
  LifeBuoy,
  CalendarDays,
  ChartNoAxesColumn,
  House,
  Inbox,
  KeyRound,
  Megaphone,
  PhoneCall,
  Settings,
  Smartphone,
  Upload,
  Users,
  AudioLines,
  AtSign,
  CreditCard,
  ShieldCheck,
  Sparkles,
  Workflow,
  type LucideIcon,
} from "lucide-react";

export type NavItem = {
  key: string;
  href: string;
  icon: LucideIcon;
  /** Only shown to the platform owner (the console). */
  platformOnly?: boolean;
  /** Only shown to this role or higher. */
  minRole?: "admin" | "owner";
};
export type NavGroup = { key: string; items: NavItem[] };

/** One list drives the sidebar and the mobile drawer. */
export const NAV: NavGroup[] = [
  {
    key: "overview",
    items: [{ key: "home", href: "/", icon: House }],
  },
  {
    key: "customers",
    items: [
      { key: "leads", href: "/leads", icon: Users },
      { key: "pipeline", href: "/pipeline", icon: KanbanSquare },
      { key: "deals", href: "/deals", icon: HandCoins },
      { key: "companies", href: "/companies", icon: Building },
      { key: "import", href: "/import", icon: Upload },
      { key: "campaigns", href: "/campaigns", icon: Megaphone },
      { key: "calls", href: "/calls", icon: PhoneCall },
      { key: "inbox", href: "/inbox", icon: Inbox },
      { key: "social", href: "/social", icon: AtSign },
      { key: "calendar", href: "/calendar", icon: CalendarDays },
      { key: "automations", href: "/automations", icon: Workflow },
    ],
  },
  {
    key: "ai",
    items: [
      { key: "agentStudio", href: "/agent-studio", icon: Bot },
      { key: "voiceStudio", href: "/voice-studio", icon: AudioLines },
      { key: "smart", href: "/smart", icon: Sparkles },
      { key: "reports", href: "/reports", icon: ChartNoAxesColumn },
    ],
  },
  {
    key: "setup",
    items: [
      { key: "workspace", href: "/workspace", icon: Building2 },
      { key: "phones", href: "/phones", icon: Smartphone },
      { key: "integrations", href: "/integrations", icon: KeyRound },
      { key: "billing", href: "/billing", icon: CreditCard, minRole: "admin" },
      { key: "settings", href: "/settings", icon: Settings },
      { key: "help", href: "/help", icon: LifeBuoy },
    ],
  },
  {
    key: "platform",
    items: [{ key: "owner", href: "/console", icon: ShieldCheck, platformOnly: true }],
  },
];

/** The navigation this user may see (UI hint only: the API checks every request). */
export function navFor(me: { user: { role: string; is_platform_owner: boolean } }): NavGroup[] {
  const rank: Record<string, number> = { viewer: 0, agent: 1, admin: 2, owner: 3 };
  return NAV.map((g) => ({
    ...g,
    items: g.items.filter(
      (i) => (!i.platformOnly || me.user.is_platform_owner) && (!i.minRole || rank[me.user.role] >= rank[i.minRole]),
    ),
  })).filter((g) => g.items.length > 0);
}
