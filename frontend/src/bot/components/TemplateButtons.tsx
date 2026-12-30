import type { TemplateButton } from "../types";

/** WhatsApp-style template buttons, with the resolved URL visible under a link button. */
export default function TemplateButtons({ buttons }: { buttons: TemplateButton[] }) {
  if (!buttons.length) return null;
  return (
    <div className="mt-1.5 divide-y divide-line/60 overflow-hidden rounded-lg border border-line/60">
      {buttons.map((button, i) => {
        const label = button.text || (button.url ? "Open link" : button.phone_number) || "Button";
        return (
          <div key={`${button.type}-${label}-${i}`} className="px-2 py-1.5 text-center">
            {button.url ? (
              <a href={button.url} target="_blank" rel="noreferrer" className="block text-[12.5px] font-medium text-sky-500 hover:underline">{label}</a>
            ) : button.phone_number ? (
              <a href={`tel:${button.phone_number}`} className="block text-[12.5px] font-medium text-sky-500 hover:underline">{label}</a>
            ) : (
              <div className="text-[12.5px] font-medium text-sky-500">{label}</div>
            )}
            {button.url && <div className="mt-0.5 break-all text-[10.5px] text-muted">{button.url}</div>}
            {button.phone_number && !button.url && <div className="mt-0.5 text-[10.5px] text-muted">{button.phone_number}</div>}
          </div>
        );
      })}
    </div>
  );
}
