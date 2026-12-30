import type { MessageRecord, Template, TemplateButton, TemplateComponent } from "../types";

/** BODY text of a template, "" if none. */
export function templateBody(components: TemplateComponent[]): string {
  return components.find((c) => c.type === "BODY")?.text ?? "";
}

/** FOOTER text of a template, "" if none. */
export function templateFooter(components: TemplateComponent[]): string {
  return components.find((c) => c.type === "FOOTER")?.text ?? "";
}

/** Highest {{n}} in the BODY — mirrors services._count_body_variables. */
export function countBodyVariables(components: TemplateComponent[]): number {
  const body = templateBody(components);
  let max = 0;
  for (const m of body.matchAll(/{{\s*(\d+)\s*}}/g)) max = Math.max(max, parseInt(m[1], 10));
  return max;
}

/**
 * The BODY with {{1}},{{2}}… filled from params in order — mirrors
 * services.render_template_body so a sent template reads exactly as the
 * customer received it. Unfilled placeholders are left as-is.
 */
export function renderTemplateBody(components: TemplateComponent[], params: string[] = []): string {
  return templateBody(components).replace(/{{\s*(\d+)\s*}}/g, (m, n) => {
    const i = parseInt(n, 10) - 1;
    return i >= 0 && i < params.length ? String(params[i]) : m;
  });
}

/** Template BUTTONS with URL {{n}} filled the way the customer received them. */
export function renderTemplateButtons(
  components: TemplateComponent[],
  params: string[] = [],
  bodyVariableCount?: number,
): TemplateButton[] {
  const bodyCount = bodyVariableCount ?? countBodyVariables(components);
  const suffix = params.length > bodyCount ? String(params[bodyCount]) : undefined;
  const fillUrl = (url: string) => url.replace(/{{\s*(\d+)\s*}}/g, (m, n) => {
    if (suffix !== undefined) return suffix;
    const i = parseInt(n, 10) - 1;
    return i >= 0 && i < params.length ? String(params[i]) : m;
  });
  const buttons: TemplateButton[] = [];
  for (const comp of components) {
    if (String(comp.type).toUpperCase() !== "BUTTONS") continue;
    for (const button of comp.buttons ?? []) {
      const item: TemplateButton = { type: String(button.type || "").toUpperCase(), text: button.text ?? "" };
      if (button.url) item.url = fillUrl(button.url);
      if (button.phone_number) item.phone_number = button.phone_number;
      if (item.text || item.url || item.phone_number) buttons.push(item);
    }
  }
  return buttons;
}

/** Buttons for a sent template: stored on the message, else rebuilt from the template. */
export function buttonsForTemplateMessage(message: MessageRecord, templates: Template[]): TemplateButton[] {
  const stored = message.metadata.template?.buttons;
  if (stored?.length) return stored;
  const name = message.metadata.template?.name ?? message.metadata.template_name;
  if (!name) return [];
  const language = message.metadata.template?.language;
  const tmpl = templates.find((t) => t.name === name && (!language || t.language === language))
    ?? templates.find((t) => t.name === name);
  if (!tmpl) return [];
  return renderTemplateButtons(tmpl.components, message.metadata.template?.params ?? [], tmpl.body_variable_count);
}

/** First name for a {{1}} greeting: strip a leading title, take the first token. */
export function firstName(full: string | null | undefined): string {
  const titles = new Set(["mr", "mrs", "ms", "dr", "smt", "shri"]);
  let toks = (full ?? "").trim().split(/\s+/).filter(Boolean);
  while (toks.length > 1 && titles.has(toks[0].toLowerCase().replace(/\.$/, ""))) toks = toks.slice(1);
  return toks[0] ?? "there";
}

/** Build a Template's components from a simple body/footer pair (submit form). */
export function componentsFrom(body: string, footer?: string): TemplateComponent[] {
  const comps: TemplateComponent[] = [{ type: "BODY", text: body }];
  const n = countBodyVariables(comps);
  if (n > 0) comps[0].example = { body_text: [Array.from({ length: n }, (_, i) => `Sample ${i + 1}`)] };
  if (footer && footer.trim()) comps.push({ type: "FOOTER", text: footer.trim() });
  return comps;
}

export const isSendable = (t: Template) => t.status === "APPROVED";

