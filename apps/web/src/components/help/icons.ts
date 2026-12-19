import { AudioLines, Bot, CreditCard, Megaphone, Rocket, ShieldCheck, Smartphone, Users, type LucideIcon } from "lucide-react";
import type { Article } from "./articles";

export const HELP_ICONS: Record<Article["icon"], LucideIcon> = {
  rocket: Rocket,
  bot: Bot,
  audio: AudioLines,
  megaphone: Megaphone,
  phone: Smartphone,
  users: Users,
  shield: ShieldCheck,
  card: CreditCard,
};
