import { Button, Sheet } from "./ui";

export function ConfirmSheet({ title, message, confirmLabel, danger, onConfirm, onCancel }: {
  title: string; message?: string; confirmLabel: string; danger?: boolean;
  onConfirm: () => void; onCancel: () => void;
}) {
  return (
    <Sheet label={title} title={title} onClose={onCancel} footer={(
      <div className="grid grid-cols-2 gap-3">
        <Button onClick={onCancel}>Cancel</Button>
        <Button kind={danger ? "delete" : "primary"} onClick={onConfirm}>{confirmLabel}</Button>
      </div>
    )}>
      {message && <p className="text-sm leading-relaxed text-muted [overflow-wrap:anywhere]">{message}</p>}
    </Sheet>
  );
}
