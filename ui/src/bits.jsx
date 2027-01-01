// Small pieces both pages use.
import { useCallback, useRef, useState } from "react";
import { Button } from "@cloudflare/kumo/components/button";
import { Dialog } from "@cloudflare/kumo/components/dialog";
import { Input } from "@cloudflare/kumo/components/input";
import { useKumoToastManager } from "@cloudflare/kumo/components/toast";
import { Tooltip } from "@cloudflare/kumo/components/tooltip";
import { ArrowLeft } from "@phosphor-icons/react/dist/csr/ArrowLeft";

export const Logo = ({ href }) => (
  <a id="logo" href={href}>
  <svg className="mark" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
    <rect x="3" y="14" width="18" height="6" rx="1.5" fill="currentColor" />
    <rect x="6" y="9" width="12" height="4" rx="1.2" fill="currentColor" opacity="0.6" />
    <rect x="9" y="4" width="6" height="4" rx="1" fill="currentColor" opacity="0.3" />
  </svg>
  PrintForge
  </a>
);

// A square icon button whose name shows when you point at it.
export const IconButton = ({ label, tip = label, ...rest }) => (
  <Tooltip content={tip} side="bottom" render={<Button size="sm" variant="ghost" shape="square" aria-label={label} {...rest} />} />
);

export const Back = (props) => <IconButton id="back" label="Back" icon={ArrowLeft} {...props} />;

// One message at a time. toast("") takes it away.
export function useToast() {
  const { add, close } = useKumoToastManager();
  const shown = useRef(null);
  return useCallback((text, { undo, stay } = {}) => {
    if (shown.current) close(shown.current);
    shown.current = text ? add({
      description: text,
      timeout: stay ? 0 : undo ? 10000 : 6000,
      ...(undo ? { actions: [{ id: "undo", size: "sm", children: "Undo", onClick: undo }] } : {}),
    }) : null;
  }, [add, close]);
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

export function NameDialog({ title, ok, start = "", placeholder = "Name", onClose, submit }) {
  const [name, setName] = useState(start);
  return (
    <FormDialog title={title} ok={ok} onClose={onClose} submit={() => submit(name)}>
      <Input id="dialog-name" aria-label="Name" placeholder={placeholder} maxLength={60} autoFocus autoComplete="off" value={name} onFocus={(e) => e.target.select()} onChange={(e) => setName(e.target.value)} />
    </FormDialog>
  );
}
