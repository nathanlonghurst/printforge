// Small pieces both pages use.
import { useCallback, useRef, useState } from "react";
import { Button } from "@cloudflare/kumo/components/button";
import { Dialog } from "@cloudflare/kumo/components/dialog";

export const Logo = () => (
  <svg className="mark" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
    <rect x="3" y="14" width="18" height="6" rx="1.5" fill="currentColor" />
    <rect x="6" y="9" width="12" height="4" rx="1.2" fill="currentColor" opacity="0.6" />
    <rect x="9" y="4" width="6" height="4" rx="1" fill="currentColor" opacity="0.3" />
  </svg>
);

export function useToast() {
  const [toast, setToast] = useState(null);
  const timer = useRef(0);
  const show = useCallback((text, { undo, stay } = {}) => {
    clearTimeout(timer.current);
    setToast(text ? { text, undo } : null);
    if (!stay) timer.current = setTimeout(() => setToast(null), undo ? 10000 : 6000);
  }, []);
  const node = toast && (
    <div id="toast" className="toast" role="status">
      <span>{toast.text}</span>
      {toast.undo && <Button id="undo" size="sm" variant="ghost" onClick={toast.undo}>Undo</Button>}
    </div>
  );
  return [show, node];
}

// A dialog with one small form. submit() may throw; its message is shown inside.
export function FormDialog({ title, ok, onClose, submit, children }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog.Root open onOpenChange={(open) => !open && onClose()}>
      <Dialog className="form-dialog">
        <form
          onSubmit={async (event) => {
            event.preventDefault();
            setBusy(true);
            try {
              await submit();
              onClose();
            } catch (e) {
              setError(e.message);
              setBusy(false);
            }
          }}
        >
          <Dialog.Title className="dialog-title">{title}</Dialog.Title>
          {children}
          {error && <p id="dialog-error" role="alert">{error}</p>}
          <div className="dialog-buttons">
            <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
            <Button type="submit" id="dialog-ok" variant="primary" loading={busy}>{ok}</Button>
          </div>
        </form>
      </Dialog>
    </Dialog.Root>
  );
}
