import type { CopyPayloadV2 } from "../../lib/types";

export function compositionText(payload: CopyPayloadV2): { id: string; text: string }[] {
  const fields: { id: string; text: string }[] = [];
  const add = (id: string, text?: string | null) => { if (text != null && text !== "") fields.push({ id, text }); };
  const content = payload.content;
  if (content.kind === "freeform") add("content.text", content.text);
  else if (content.kind === "blocks") content.blocks.forEach((block, index) => {
    add(`content.blocks.${index}.label`, block.label); add(`content.blocks.${index}.text`, block.text);
  });
  else content.sections.forEach((section, index) => {
    const prefix = `content.sections.${index}`;
    add(`${prefix}.title`, section.title); add(`${prefix}.body`, section.body);
    section.items.forEach((block, item) => {
      add(`${prefix}.items.${item}.label`, block.label); add(`${prefix}.items.${item}.text`, block.text);
    });
  });
  return fields;
}

export function editCompositionText(payload: CopyPayloadV2, id: string, value: string): CopyPayloadV2 {
  const next = structuredClone(payload);
  const content = next.content;
  const parts = id.split(".");
  if (content.kind === "freeform" && id === "content.text") content.text = value;
  else if (content.kind === "blocks" && parts[1] === "blocks") {
    const block = content.blocks[Number(parts[2])];
    if (parts[3] === "label") block.label = value;
    if (parts[3] === "text") block.text = value;
  } else if (content.kind === "layout_brief" && parts[1] === "sections") {
    const section = content.sections[Number(parts[2])];
    if (parts[3] === "title") section.title = value;
    if (parts[3] === "body") section.body = value;
    if (parts[3] === "items") {
      const block = section.items[Number(parts[4])];
      if (parts[5] === "label") block.label = value;
      if (parts[5] === "text") block.text = value;
    }
  }
  return next;
}
