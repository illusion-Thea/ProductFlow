export const ACTIVE_IMAGE_SET_STORAGE_KEY = "productflow.image-set.active-id";

export type ImageSetStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export function getActiveImageSetStorage(): ImageSetStorage | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export function imageSetIdFromLocation(pathname: string, search: string): string | null {
  if (pathname !== "/product-images") {
    return null;
  }
  return new URLSearchParams(search).get("set") || null;
}

export function readActiveImageSetId(storage: ImageSetStorage): string | null {
  try {
    return storage.getItem(ACTIVE_IMAGE_SET_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function syncActiveImageSetId(storage: ImageSetStorage, pathname: string, search: string): string | null {
  if (pathname !== "/product-images") {
    return readActiveImageSetId(storage);
  }

  const id = imageSetIdFromLocation(pathname, search);
  if (id) {
    try {
      storage.setItem(ACTIVE_IMAGE_SET_STORAGE_KEY, id);
    } catch {
      // Session storage is a best-effort navigation aid.
    }
  } else {
    try {
      storage.removeItem(ACTIVE_IMAGE_SET_STORAGE_KEY);
    } catch {
      // Session storage is a best-effort navigation aid.
    }
  }
  return id;
}

export function imageSetSidebarTarget(pathname: string, search: string, rememberedId: string | null): string {
  const id = pathname === "/product-images" ? imageSetIdFromLocation(pathname, search) : rememberedId;
  return id ? `/product-images?set=${encodeURIComponent(id)}` : "/product-images";
}

export function clearActiveImageSetId(storage: ImageSetStorage): void {
  try {
    storage.removeItem(ACTIVE_IMAGE_SET_STORAGE_KEY);
  } catch {
    // Session storage is a best-effort navigation aid.
  }
}
