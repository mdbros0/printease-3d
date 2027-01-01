import { lazy, type ComponentType } from "react";
import { Banner, Button } from "./components/ui";

const TRIED = "printhub:reloaded";

function Missing() {
  return (
    <div className="space-y-3 p-4">
      <Banner kind="error" role="alert">This page couldn&apos;t load. Is the PC with PrintEase 3D on?</Banner>
      <Button onClick={() => location.reload()}>Try again</Button>
    </div>
  );
}

/** A screen that is downloaded when it is opened. After an app update the old file is gone: the page then reloads itself, once. */
export function lazyScreen<P extends object>(load: () => Promise<ComponentType<P>>, reload: () => void = () => location.reload()) {
  return lazy(async () => {
    try {
      const screen = await load();
      sessionStorage.removeItem(TRIED);
      return { default: screen };
    } catch (e) {
      console.error("screen failed to load", e);
      if (!sessionStorage.getItem(TRIED)) { sessionStorage.setItem(TRIED, "1"); reload(); }
      return { default: Missing as ComponentType<P> };
    }
  });
}
