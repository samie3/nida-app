import {
  Archive,
  Ban,
  BellRing,
  CalendarCheck,
  CalendarClock,
  CircleCheck,
  CircleDot,
  CircleQuestionMark,
  CircleSlash,
  CircleX,
  Clock,
  Hourglass,
  type LucideIcon,
  Minus,
  Pause,
  PencilLine,
  PhoneCall,
  PhoneMissed,
  PhoneOff,
  PhoneOutgoing,
  Play,
  PowerOff,
  Square,
  ThumbsDown,
  ThumbsUp,
  TriangleAlert,
  Trophy,
  Upload,
  UserX,
  Voicemail,
} from "lucide-react";

/**
 * One icon per status word, shared by every list (campaigns, calls, deals, invoices, files…), so the same
 * state always looks the same. Lists pass the key they already use for the label and tone.
 */
export const STATUS_ICONS: Record<string, LucideIcon> = {
  // campaigns
  draft: PencilLine,
  running: Play,
  paused: Pause,
  completed: CircleCheck,
  stopped: Square,
  archived: Archive,
  // calls
  queued: Clock,
  dialing: PhoneOutgoing,
  ringing: BellRing,
  in_progress: PhoneCall,
  answered: PhoneCall,
  no_answer: PhoneMissed,
  busy: PhoneOff,
  voicemail: Voicemail,
  failed: CircleX,
  canceled: CircleSlash,
  // call outcomes
  interested: ThumbsUp,
  meeting: CalendarCheck,
  callback: CalendarClock,
  not_interested: ThumbsDown,
  opt_out: Ban,
  wrong_number: PhoneOff,
  // campaign leads / automation runs
  pending: Clock,
  waiting: Clock,
  calling: PhoneOutgoing,
  done: CircleCheck,
  blocked: Ban,
  // deals
  open: CircleDot,
  won: Trophy,
  lost: CircleX,
  // billing
  trialing: Hourglass,
  active: CircleCheck,
  past_due: TriangleAlert,
  expired: CircleX,
  none: Minus,
  paid: CircleCheck,
  void: Ban,
  mismatch: TriangleAlert,
  unknown_invoice: CircleQuestionMark,
  // calendar
  booked: CalendarCheck,
  no_show: UserX,
  // files
  extracted: CircleCheck,
  unsupported: TriangleAlert,
  uploaded: Upload,
  // misc
  inactive: PowerOff,
  disabled: PowerOff,
};

/** Invoices read "open" as "waiting to be paid", not "open deal". */
export const INVOICE_ICONS: Record<string, LucideIcon> = { ...STATUS_ICONS, open: Clock };

export const statusIcon = (status: string | null | undefined, map: Record<string, LucideIcon> = STATUS_ICONS) =>
  (status && map[status]) || undefined;
