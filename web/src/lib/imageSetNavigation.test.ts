import { describe, expect, it } from "vitest";

import {
  ACTIVE_IMAGE_SET_STORAGE_KEY,
  clearActiveImageSetId,
  getActiveImageSetStorage,
  imageSetSidebarTarget,
  readActiveImageSetId,
  syncActiveImageSetId,
  type ImageSetStorage,
} from "./imageSetNavigation";

function createStorage(initial: Record<string, string> = {}): ImageSetStorage {
  const values = new Map(Object.entries(initial));
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  };
}

describe("image set navigation", () => {
  it("remembers the set on the product image route", () => {
    const storage = createStorage();

    expect(syncActiveImageSetId(storage, "/product-images", "?set=set-123")).toBe("set-123");
    expect(readActiveImageSetId(storage)).toBe("set-123");
  });

  it("clears the remembered set when the product image route has no set", () => {
    const storage = createStorage({ [ACTIVE_IMAGE_SET_STORAGE_KEY]: "set-123" });

    expect(syncActiveImageSetId(storage, "/product-images", "")).toBeNull();
    expect(readActiveImageSetId(storage)).toBeNull();
  });

  it("does not overwrite the remembered set on another route", () => {
    const storage = createStorage({ [ACTIVE_IMAGE_SET_STORAGE_KEY]: "set-123" });

    expect(syncActiveImageSetId(storage, "/products", "?set=set-456")).toBe("set-123");
    expect(readActiveImageSetId(storage)).toBe("set-123");
  });

  it("uses the current set while on the product image route and the remembered set elsewhere", () => {
    expect(imageSetSidebarTarget("/product-images", "?set=current", "remembered")).toBe(
      "/product-images?set=current",
    );
    expect(imageSetSidebarTarget("/product-images", "", "remembered")).toBe("/product-images");
    expect(imageSetSidebarTarget("/products", "", "remembered")).toBe("/product-images?set=remembered");
    expect(imageSetSidebarTarget("/products", "", null)).toBe("/product-images");
  });

  it("clears the remembered set on logout", () => {
    const storage = createStorage({ [ACTIVE_IMAGE_SET_STORAGE_KEY]: "set-123" });

    clearActiveImageSetId(storage);

    expect(readActiveImageSetId(storage)).toBeNull();
  });

  it("degrades safely when session storage is unavailable", () => {
    const storage: ImageSetStorage = {
      getItem: () => { throw new Error("storage unavailable"); },
      setItem: () => { throw new Error("storage unavailable"); },
      removeItem: () => { throw new Error("storage unavailable"); },
    };

    expect(readActiveImageSetId(storage)).toBeNull();
    expect(syncActiveImageSetId(storage, "/product-images", "?set=set-123")).toBe("set-123");
    expect(syncActiveImageSetId(storage, "/product-images", "")).toBeNull();
    expect(() => clearActiveImageSetId(storage)).not.toThrow();
    expect(getActiveImageSetStorage()).toBeNull();
  });
});
