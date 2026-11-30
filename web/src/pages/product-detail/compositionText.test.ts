import { describe, expect, it } from "vitest";
import type { CopyPayloadV2 } from "../../lib/types";
import { compositionText, editCompositionText } from "./compositionText";
import { previewCopyText } from "./prototypeExecution";

describe("composition text contract", () => {
  const copy: CopyPayloadV2 = { version: 2, summary: "hidden metadata", content: { kind: "layout_brief", sections: [
    { id: "s", title: "Title", body: "Body", visual_hint: "hidden", items: [{ id: "i", label: "Label", text: "Text", note: "hidden" }] },
  ] } };
  it("shows every printable label and body in exactly the renderer order", () => {
    expect(compositionText(copy)).toEqual([
      { id: "content.sections.0.title", text: "Title" }, { id: "content.sections.0.body", text: "Body" },
      { id: "content.sections.0.items.0.label", text: "Label" }, { id: "content.sections.0.items.0.text", text: "Text" },
    ]);
    expect(previewCopyText(copy)).toBe("Title\nBody\nLabel\nText");
  });
  it("changes only the selected printable field without flattening metadata", () => {
    const updated = editCompositionText(copy, "content.sections.0.items.0.text", "本地修改");
    expect(compositionText(updated).at(-1)?.text).toBe("本地修改");
    expect(updated.summary).toBe(copy.summary);
    expect(copy.content).not.toBe(updated.content);
    expect(compositionText(copy).at(-1)?.text).toBe("Text");
  });
  it("retains whitespace and an empty draft for server validation", () => {
    const updated = editCompositionText(copy, "content.sections.0.body", "A  B\nC");
    expect(compositionText(updated)[1].text).toBe("A  B\nC");
    const empty = editCompositionText({ version: 2, summary: "s", content: { kind: "freeform", text: "abc" } }, "content.text", "");
    expect(empty.content).toEqual({ kind: "freeform", text: "" });
  });
});
