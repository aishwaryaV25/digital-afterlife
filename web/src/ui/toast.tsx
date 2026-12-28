import { Toast } from "@base-ui/react/toast";
import { CheckCircleIcon, WarningCircleIcon, XIcon } from "@phosphor-icons/react";

export const toasts = Toast.createToastManager();

export const tell = (title: string, description?: string) => toasts.add({ title, description });

/** For what a recovery would undo if the vault were lost before the nodes know of it. */
export const tellChange = (title: string, { recorded }: { recorded: boolean }) =>
  tell(title, recorded ? undefined : "Too few computers have this on record yet. If the vault were lost right now, it would be undone.");

export const complain = (error: unknown) =>
  toasts.add({
    type: "error",
    title: "That did not work",
    description: error instanceof Error ? error.message : String(error),
    timeout: 9000,
    priority: "high",
  });

function Each() {
  const { toasts: current } = Toast.useToastManager();
  return current.map((toast) => (
    <Toast.Root key={toast.id} toast={toast} className="toast" swipeDirection="right">
      {toast.type === "error" ? (
        <WarningCircleIcon size={20} weight="fill" aria-hidden />
      ) : (
        <CheckCircleIcon size={20} weight="fill" aria-hidden />
      )}
      <div className="toast-text">
        <Toast.Title render={<p />} />
        <Toast.Description />
      </div>
      <Toast.Close aria-label="Dismiss">
        <XIcon aria-hidden />
      </Toast.Close>
    </Toast.Root>
  ));
}

export function Toasts() {
  return (
    <Toast.Portal>
      <Toast.Viewport className="toasts">
        <Each />
      </Toast.Viewport>
    </Toast.Portal>
  );
}
