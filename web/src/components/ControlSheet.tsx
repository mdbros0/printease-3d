import type { Caps, PrinterState } from "../types";
import { Controls, type SheetTab } from "./Controls";
import { Sheet } from "./ui";

export type { SheetTab } from "./Controls";

export function ControlSheet({ status, caps, initialTab, onClose }: {
  status: PrinterState; caps: Caps; initialTab: SheetTab; onClose: () => void;
}) {
  return (
    <Sheet label="Printer controls" title="Controls" onClose={onClose}>
      <Controls status={status} caps={caps} initialTab={initialTab} />
    </Sheet>
  );
}
