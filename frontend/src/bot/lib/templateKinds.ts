import type { Conversation } from "../types";

export const isPlugSales = (username?: string | null) => (username ?? "").trim().toLowerCase() === "plugsales";

export type TemplateKind = {
  name: string;
  label: string;
  color: string;
};

/** Plug-sales templates mapped to the customer stage staff need to see. */
const KINDS: Record<string, Omit<TemplateKind, "name">> = {
  website_brief_start: { label: "Website onboarding", color: "#0ea5e9" },
  plug_blog_update: { label: "Website blog", color: "#6366f1" },
  pick_slot_msg: { label: "Consult · pick slot", color: "#f59e0b" },
  slot_confirmation: { label: "Consult booked", color: "#22c55e" },
  abandoned_checkout_message: { label: "Abandoned checkout", color: "#ef4444" },
  meta_leads_msg: { label: "Meta lead", color: "#ec4899" },
  unable_to_reach_msg: { label: "Missed call", color: "#f97316" },
  script_ready: { label: "Script ready", color: "#14b8a6" },
  plug_video_ready: { label: "Video ready", color: "#8b5cf6" },
  video_post: { label: "Video posted", color: "#a855f7" },
  new_lead_update: { label: "Team lead alert", color: "#64748b" },
};

/** Internal Plug-sales test chats. They stay in Other. */
const OTHER_PHONES = new Set([
  "918238899373", // Prey Patel
  "919599245239", // aditya_test
  "918826027282", // Bhavesh
  "919000095011", // SEO Test
  "918787878787", // 8787878787
]);

function phoneDigits(phone: string): string {
  return phone.replace(/\D/g, "");
}

export function isPlugSalesOtherContact(c: Conversation): boolean {
  const digits = phoneDigits(c.contact_phone ?? "");
  if (!digits) return false;
  if (OTHER_PHONES.has(digits)) return true;
  const tail = digits.slice(-10);
  return [...OTHER_PHONES].some((stored) => stored.endsWith(tail));
}

const GROUP_ORDER = [
  "website_brief_start",
  "pick_slot_msg",
  "slot_confirmation",
  "unable_to_reach_msg",
  "abandoned_checkout_message",
  "meta_leads_msg",
  "script_ready",
  "plug_video_ready",
  "video_post",
  "plug_blog_update",
  "new_lead_update",
];

function humanize(name: string): string {
  return name.replace(/_/g, " ").replace(/\b\w/g, (ch) => ch.toUpperCase());
}

/** Template name from the stored field, or from the inbox preview of older chats. */
export function templateNameOf(c: Conversation): string | null {
  const grouped = c.inbox_kind?.trim();
  if (grouped) return grouped;
  const stored = c.last_template_name?.trim();
  if (stored) return stored;
  const text = c.last_message_text ?? "";
  const preview = text.match(/^📋\s+(\S+)/);
  if (preview) return preview[1];
  if (text.includes("Plug SEO-GEO Agent")) return "website_brief_start";
  return null;
}

export function templateKindOf(c: Conversation): TemplateKind | null {
  if (isPlugSalesOtherContact(c)) return null;
  const name = templateNameOf(c);
  if (!name) return null;
  const known = KINDS[name];
  return { name, label: known?.label ?? humanize(name), color: known?.color ?? "#64748b" };
}

export function templateGroupRank(name: string | null): number {
  if (!name) return GROUP_ORDER.length + 1;
  const index = GROUP_ORDER.indexOf(name);
  return index === -1 ? GROUP_ORDER.length : index;
}
