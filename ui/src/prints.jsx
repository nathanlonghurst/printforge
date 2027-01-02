// What the home page and the "Add object" sidebar share: the list of prints,
// searching, sorting, and sorting into real folders.
import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@cloudflare/kumo/components/button";
import { Collapsible } from "@cloudflare/kumo/components/collapsible";
import { DropdownMenu } from "@cloudflare/kumo/components/dropdown";
import { Input } from "@cloudflare/kumo/components/input";
import { InputGroup } from "@cloudflare/kumo/components/input-group";
import { Select } from "@cloudflare/kumo/components/select";
import { CaretRight } from "@phosphor-icons/react/dist/csr/CaretRight";
import { DotsThree } from "@phosphor-icons/react/dist/csr/DotsThree";
import { FunnelSimple } from "@phosphor-icons/react/dist/csr/FunnelSimple";
import { MagnifyingGlass } from "@phosphor-icons/react/dist/csr/MagnifyingGlass";
import { DRAG_TYPE, api, folderCall, importFile, post } from "./api.js";
import { FormDialog, NameDialog } from "./bits.jsx";
import { takePictures } from "./thumbs.js";

export const parentOf = (path) => path.split("/").slice(0, -1).join("/");
export const nameOf = (path) => path.split("/").pop() || "All prints";
export const inside = (path, folder) => !folder || path === folder || path.startsWith(`${folder}/`);

export function useLibrary() {
  const [data, setData] = useState({ items: [], folders: [], home: "", loaded: false, error: "" });
  const last = useRef("");
  const load = useCallback(async () => {
    try {
      const res = await api("/api/library");
      if (!res.ok) throw new Error(res.status === 403 ? "This link has expired. Open the library again from your AI app or with “printforge library”." : `Server error (${res.status}).`);
      const next = await res.json();
      if (document.body.classList.contains("moving")) return; // don't redraw under a drag
      const text = JSON.stringify(next);
      if (text === last.current) return;
      last.current = text;
      setData({ ...next, loaded: true, error: "" });
      takePictures(next.items, (item) => setData((d) => ({ ...d, items: d.items.map((i) => (i.slug === item.slug ? item : i)) })));
    } catch (error) {
      const text = error instanceof TypeError ? "PrintForge is not running." : error.message;
      setData((d) => (d.items.length ? d : { ...d, loaded: true, error: text })); // keep the list through a hiccup
    }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, 4000);
    return () => clearInterval(timer);
  }, [load]);
  return [data, load];
}

// ---- search and sort -------------------------------------------------------
export const matches = (item, query) => {
  const text = [item.name, item.slug, item.description, ...item.tags, item.kind, item.folder].join(" ").toLowerCase();
  return query.toLowerCase().split(/\s+/).every((word) => text.includes(word));
};

const { compare } = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
const ORDERS = {
  "": (a, b) => compare(a.slug, b.slug), // like the folders themselves in Finder
  name: (a, b) => compare(a.name, b.name),
  recent: (a, b) => b.updated - a.updated,
};
const remembered = () => { try { return localStorage.getItem("printforge-order") || ""; } catch { return ""; } };

export function useOrder() {
  const [order, set] = useState(remembered);
  const change = (next) => {
    set(next);
    try { localStorage.setItem("printforge-order", next); } catch { /* private window */ }
  };
  return [order, change, (items) => items.toSorted(ORDERS[order] || ORDERS[""])];
}

export function SearchBar({ id, inputRef, query, setQuery, order, setOrder }) {
  return (
    <div className="search-bar">
      <InputGroup size="sm">
        <InputGroup.Addon><MagnifyingGlass /></InputGroup.Addon>
        <InputGroup.Input ref={inputRef} id={id} type="search" placeholder="Search" aria-label="Search your prints" autoComplete="off" value={query} onChange={(e) => setQuery(e.target.value)} />
      </InputGroup>
      <DropdownMenu>
        <DropdownMenu.Trigger render={<Button size="sm" shape="square" variant={order ? "secondary" : "ghost"} icon={FunnelSimple} className="filter-btn" aria-label="Filter" />} />
        <DropdownMenu.Content align="end">
          {[["name", "Name"], ["recent", "Recent"]].map(([key, label]) => (
            <DropdownMenu.CheckboxItem key={key} data-order={key} checked={order === key} onCheckedChange={(on) => setOrder(on ? key : "")}>{label}</DropdownMenu.CheckboxItem>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu>
    </div>
  );
}

// ---- dragging prints onto folders ------------------------------------------
export const dragPrint = (item) => ({
  draggable: true,
  onDragStart: (event) => {
    event.dataTransfer.setData(DRAG_TYPE, item.slug);
    event.dataTransfer.effectAllowed = "copyMove";
    document.body.classList.add("moving");
  },
  onDragEnd: () => document.body.classList.remove("moving"),
});

export function DropFolder({ path, onPrint, className = "", ...rest }) {
  const [over, setOver] = useState(false);
  const accepts = (event) => event.dataTransfer.types.includes(DRAG_TYPE);
  return (
    <div
      {...rest} className={`drop-folder ${className} ${over ? "over" : ""}`}
      onDragOver={(event) => { if (accepts(event)) { event.preventDefault(); event.stopPropagation(); setOver(true); } }}
      onDragLeave={(event) => !event.currentTarget.contains(event.relatedTarget) && setOver(false)}
      onDrop={(event) => {
        if (!accepts(event)) return;
        event.preventDefault();
        event.stopPropagation();
        setOver(false);
        onPrint(event.dataTransfer.getData(DRAG_TYPE), path);
      }}
    />
  );
}

export function FolderMenu({ path, organize, className = "" }) {
  return (
    <DropdownMenu>
      <DropdownMenu.Trigger render={<Button size="xs" shape="square" variant="ghost" icon={DotsThree} className={`folder-menu ${className}`} aria-label={`Change the folder ${nameOf(path)}`} />} />
      <DropdownMenu.Content align="start">
        <DropdownMenu.Item data-do="new" onClick={() => organize.ask({ kind: "new", folder: path })}>New folder inside</DropdownMenu.Item>
        <DropdownMenu.Item data-do="rename" onClick={() => organize.ask({ kind: "rename", folder: path })}>Rename</DropdownMenu.Item>
        <DropdownMenu.Item data-do="remove" onClick={() => organize.removeFolder(path)}>Remove, keep the prints</DropdownMenu.Item>
      </DropdownMenu.Content>
    </DropdownMenu>
  );
}

// The real folders, with the prints in them. `flat` leaves the folders out.
export function PrintTree({ items, folders, flat, organize, row }) {
  const [closed, setClosed] = useState({});
  const list = (these) => these.length > 0 && <ul>{these.map(row)}</ul>;
  const level = (path) => <>{folders.filter((f) => parentOf(f) === path).map(branch)}{list(items.filter((i) => i.folder === path))}</>;
  const branch = (path) => (
    <DropFolder key={path} path={path} onPrint={organize.drop} data-shelf-folder={path}>
      <Collapsible.Root open={!closed[path]} onOpenChange={(now) => setClosed({ ...closed, [path]: !now })}>
        <div className="shelf-row">
          <Collapsible.Trigger render={<Button size="sm" variant="ghost" className="fold" />}>
            <CaretRight size={10} weight="bold" className="caret" /><span>{nameOf(path)}</span>
            <span className="count">{items.filter((i) => inside(i.folder, path)).length}</span>
          </Collapsible.Trigger>
          <FolderMenu path={path} organize={organize} />
        </div>
        <Collapsible.Panel className="shelf-inside">{level(path)}</Collapsible.Panel>
      </Collapsible.Root>
    </DropFolder>
  );
  return flat ? list(items) : level("");
}

// Everything that changes folders. `dialog` goes somewhere in the page.
export function useOrganize({ items, folders, load, toast, onFolder }) {
  const [asked, ask] = useState(null);
  const said = (promise) => promise.catch((e) => toast(e.message));

  const move = async (item, folder) => {
    if (!item || item.folder === folder) return;
    await folderCall("move", { slug: item.slug, folder });
    document.body.classList.remove("moving");
    await load();
    toast(`Moved “${item.name}” to ${nameOf(folder)}.`, {
      undo: () => said(folderCall("move", { slug: item.slug, folder: item.folder }).then(() => toast(`Moved “${item.name}” back.`))).then(load),
    });
  };
  const removeFolder = (path) => said((async () => {
    const up = await folderCall("remove", { folder: path });
    await load();
    onFolder?.(path, up);
    toast(`Removed the folder “${nameOf(path)}”. Anything inside moved to ${nameOf(up)}.`);
  })());
  const putBack = ({ id, name }) => said(post(`/api/trash/${id}/restore`, {}).then(() => toast(`Put “${name}” back.`))).then(load);
  const trash = (item) => said((async () => {
    const { trash_id: id } = await (await post(`/api/m/${item.slug}/trash`, {})).json();
    await load();
    toast(`Moved “${item.name}” to the trash.`, {
      undo: () => putBack({ id, name: item.name }),
    });
  })());
  const bringIn = async (files, folder) => {
    const added = [];
    for (const one of files) {
      toast(`Importing “${one.name}”…`, { stay: true });
      try {
        added.push(await importFile(one, folder));
      } catch (e) {
        await load();
        toast(e.message);
        return null;
      }
    }
    await load();
    toast("");
    return added;
  };

  const close = () => ask(null);
  let dialog = null;
  if (asked?.kind === "move") {
    dialog = <MoveDialog item={asked.item} folders={folders} onClose={close} submit={async (to) => move(asked.item, to)} />;
  } else if (asked) {
    const { kind, folder } = asked;
    dialog = (
      <NameDialog
        title={kind === "rename" ? "Rename folder" : folder ? `New folder in ${nameOf(folder)}` : "New folder"} ok={kind === "rename" ? "Rename" : "Create"}
        start={kind === "rename" ? nameOf(folder) : ""} placeholder="Folder name" onClose={close}
        submit={async (name) => {
          const path = await folderCall(kind === "rename" ? "rename" : "create", { folder, name });
          await load();
          if (kind === "rename") onFolder?.(folder, path);
        }}
      />
    );
  }
  const drop = (slug, path) => said(move(items.find((i) => i.slug === slug), path));
  return { ask, move, drop, removeFolder, trash, putBack, bringIn, dialog };
}

const NEW = "\n"; // no folder can have this name

function MoveDialog({ item, folders, onClose, submit }) {
  const [name, setName] = useState("");
  const [target, setTarget] = useState(folders.length ? item.folder : NEW);
  return (
    <FormDialog title={`Move “${item.name}”`} ok="Move" onClose={onClose} submit={async () => submit(target === NEW ? await folderCall("create", { name }) : target)}>
      <Select
        id="dialog-folder" aria-label="Folder" value={target} onValueChange={(v) => v !== null && setTarget(v)}
        items={[{ value: "", label: "All prints" }, ...folders.map((f) => ({ value: f, label: f.replaceAll("/", " / ") })), { value: NEW, label: "New folder…" }]}
      />
      {target === NEW && <Input id="dialog-name" aria-label="Folder name" placeholder="Folder name" maxLength={60} autoFocus autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />}
    </FormDialog>
  );
}
