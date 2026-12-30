import { useEffect, useMemo, useState } from "react";
import type { Conversation, ConversationStatus } from "../types";
import { useStore } from "../store";
import { Avatar, DENSITY, Icon, listTime, displayName } from "../lib/ui";
import { isPlugSales, templateGroupRank, templateKindOf } from "../lib/templateKinds";

const FILTERS = ["all", "unread", "template"] as const;
type Filter = (typeof FILTERS)[number];
/** The pills render a label map rather than the key: "Template msg." cannot come
 * from `capitalize` on a key. */
const FILTER_LABEL: Record<Filter, string> = { all: "All", unread: "Unread", template: "Template msg." };
const TIER: Record<ConversationStatus, number> = { open: 0, resolved: 1, expired: 2 };

/** Status dot: red expired · grey resolved · amber agent handling · green bot active. */
export function StatusDot({ c }: { c: Conversation }) {
  const [color, title] =
    c.status === "expired" ? ["bg-red-500", "expired (24h window closed)"]
    : c.status === "resolved" ? ["bg-muted/60", "resolved"]
    : c.bot_paused ? ["bg-amber-500", "agent handling"]
    : ["bg-emerald-500", "bot active"];
  return <span title={title} className={`inline-block h-2 w-2 shrink-0 rounded-full ${color}`} />;
}

function previewText(c: Conversation): string {
  const raw = c.last_message_text ?? "—";
  return `${c.last_message_direction === "outgoing" ? "You: " : ""}${raw}`;
}

export default function ConversationList({ selectedId, onSelect }: { selectedId: string | null; onSelect: (id: string) => void }) {
  const { conversations, density, hasMoreConversations, loadMoreConversations, convCounts, setConversationView, ensureTemplateConversations, client } = useStore();
  const plugsales = isPlugSales(client.username);
  const d = DENSITY[density];
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  // Which server view this tab reads. All/Unread share one; Template msg. pages
  // separately, so a clinic with 1200 of them never drags them through All.
  // Plug-sales has no tabs: it loads both views into one grouped list.
  const view = !plugsales && filter === "template" ? "template" : "inbox";
  useEffect(() => {
    setConversationView(view);
    if (plugsales) ensureTemplateConversations();
  }, [view, plugsales, setConversationView, ensureTemplateConversations]);

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return conversations
      .filter((c) => plugsales || (filter === "template" ? c.awaiting_template_reply : !c.awaiting_template_reply))
      .filter((c) => plugsales || filter !== "unread" || c.unread_count > 0)
      .filter((c) => {
        if (!needle) return true;
        const kind = plugsales ? templateKindOf(c) : null;
        return (c.contact_name ?? "").toLowerCase().includes(needle)
          || c.contact_phone.includes(needle)
          || (c.last_message_text ?? "").toLowerCase().includes(needle)
          || (kind?.label ?? "").toLowerCase().includes(needle)
          || (kind?.name ?? "").toLowerCase().includes(needle);
      })
      .sort((a, b) => {
        if (plugsales) {
          const group = templateGroupRank(templateKindOf(a)?.name ?? null) - templateGroupRank(templateKindOf(b)?.name ?? null);
          if (group) return group;
        }
        return TIER[a.status] - TIER[b.status] || ((b.last_message_at ?? "") < (a.last_message_at ?? "") ? -1 : 1);
      });
  }, [conversations, filter, q, plugsales]);

  // Only the unread figure is actionable; a running total of every conversation
  // ever would just grow without telling anyone anything.
  // Both figures describe All/Unread only: once the template tab has been
  // opened its rows live in the same array and would otherwise be counted here.
  const inboxRows = useMemo(() => plugsales ? conversations : conversations.filter((c) => !c.awaiting_template_reply), [conversations, plugsales]);
  const unreadChats = useMemo(() => inboxRows.filter((c) => c.unread_count > 0).length, [inboxRows]);
  const unread = inboxRows.reduce((n, c) => n + c.unread_count, 0);
  const more = plugsales ? (hasMoreConversations("inbox") || hasMoreConversations("template")) : hasMoreConversations(view);
  const loadMore = () => {
    if (plugsales) {
      if (hasMoreConversations("inbox")) void loadMoreConversations("inbox");
      if (hasMoreConversations("template")) void loadMoreConversations("template");
      return;
    }
    void loadMoreConversations(view);
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="border-b border-line px-3 py-2.5">
        <div className="flex items-center gap-2">
          <span className="text-[13px] font-semibold">Inbox</span>
          {unread > 0 && <span className="rounded-full bg-emerald-500 px-1.5 text-[10.5px] font-semibold text-white tabular-nums">{unread}</span>}
        </div>
        <div className="mt-2 flex items-center gap-2 rounded-lg border border-line bg-panel2 px-2">
          <Icon name="search" size={13} className="text-muted" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={plugsales ? "Search name, phone, message or type" : "Search name, phone or message"} className="w-full bg-transparent py-1.5 text-[12.5px] outline-none placeholder:text-muted" />
        </div>
        {!plugsales && (
          <div className="mt-2 flex gap-1 overflow-x-auto">
            {FILTERS.map((f) => (
              <button key={f} onClick={() => setFilter(f)} className={`shrink-0 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[11.5px] ${filter === f ? "bg-accent/15 text-ink" : "text-muted hover:text-ink"}`}>
                {FILTER_LABEL[f]}
                {f === "unread" && <span className="text-muted/70 tabular-nums"> {unreadChats}</span>}
                {f === "template" && convCounts.template > 0 && <span className="text-muted/70 tabular-nums"> {convCounts.template}</span>}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto" onScroll={(e) => { const el = e.currentTarget; if (more && el.scrollHeight - el.scrollTop - el.clientHeight < 240) loadMore(); }}>
        {rows.map((c, i) => {
          const kind = plugsales ? templateKindOf(c) : null;
          const prev = plugsales && i > 0 ? templateKindOf(rows[i - 1]) : null;
          const showGroup = plugsales && (kind?.name ?? "") !== (prev?.name ?? "") && (i === 0 || kind || prev);
          const groupLabel = kind?.label ?? "Other";
          const groupColor = kind?.color ?? "#64748b";
          return (
            <div key={c.id}>
              {showGroup && <div className="sticky top-0 z-10 border-b border-line/60 bg-panel px-3 py-1.5 text-[11px] font-semibold" style={{ color: groupColor }}>{groupLabel}</div>}
              <button onClick={() => onSelect(c.id)} className={`flex w-full items-center gap-2.5 border-b border-line/60 px-3 text-left ${d.pad} ${selectedId === c.id ? "bg-panel2" : "hover:bg-panel2/60"}`} style={kind ? { boxShadow: `inset 3px 0 0 ${kind.color}` } : undefined}>
                <Avatar name={displayName(c.contact_name, c.contact_phone)} size={38} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <StatusDot c={c} />
                    <span className={`truncate font-medium ${d.text}`}>{displayName(c.contact_name, c.contact_phone)}</span>
                    <span className="ml-auto shrink-0 text-[10.5px] text-muted">{listTime(c.last_message_at ?? c.created_at)}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="truncate text-[12px] text-muted">{previewText(c)}</span>
                    {c.unread_count > 0 && <span className="ml-auto shrink-0 rounded-full bg-emerald-500 px-1.5 text-[10px] font-semibold text-white tabular-nums">{c.unread_count}</span>}
                  </div>
                </div>
              </button>
            </div>
          );
        })}
        {rows.length === 0 && <div className="py-16 text-center text-[13px] text-muted">No conversations</div>}
        {more && <button onClick={loadMore} className="w-full py-3 text-center text-[11.5px] text-muted hover:text-ink">Load more…</button>}
      </div>
    </div>
  );
}
