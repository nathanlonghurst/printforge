// The editor's left sidebar. First just "Add object"; then your objects, in
// your folders, to drag into the space or add with +.
import { useRef, useState } from "react";
import { Button } from "@cloudflare/kumo/components/button";
import { Collapsible } from "@cloudflare/kumo/components/collapsible";
import { Sidebar } from "@cloudflare/kumo/components/sidebar";
import { CaretRight } from "@phosphor-icons/react/dist/csr/CaretRight";
import { FolderPlus } from "@phosphor-icons/react/dist/csr/FolderPlus";
import { Plus } from "@phosphor-icons/react/dist/csr/Plus";
import { X } from "@phosphor-icons/react/dist/csr/X";
import { IconButton } from "./bits.jsx";
import { DropFolder, FolderMenu, SearchBar, dragPrint, inside, matches, nameOf, parentOf, useLibrary, useOrder, useOrganize } from "./prints.jsx";
import { thumbUrl } from "./thumbs.js";

export function AddPanel({ open, setOpen, onAdd, toast }) {
  return (
    <Sidebar id="shelf" aria-label="Add objects">
      {open ? <Objects onAdd={onAdd} toast={toast} onClose={() => setOpen(false)} /> : (
        <Sidebar.Header className="side-top">
          <Button id="add-object" size="sm" icon={Plus} onClick={() => setOpen(true)}>Add object</Button>
        </Sidebar.Header>
      )}
    </Sidebar>
  );
}

function Objects({ onAdd, toast, onClose }) {
  const [{ items, folders, loaded, error }, load] = useLibrary();
  const [query, setQuery] = useState("");
  const [order, setOrder, sorted] = useOrder();
  const [closed, setClosed] = useState({});
  const organize = useOrganize({ items, folders, load, toast });
  const file = useRef(null);
  const objects = sorted(items.filter((i) => i.kind !== "space"));
  const words = query.trim();
  const found = words ? objects.filter((i) => matches(i, words)) : objects;

  const list = (these) => these.length > 0 && <ul>{these.map((i) => <Item key={i.slug} item={i} onAdd={onAdd} />)}</ul>;
  const branch = (path) => (
    <DropFolder key={path} path={path} onPrint={organize.drop} data-shelf-folder={path}>
      <Collapsible.Root open={!closed[path]} onOpenChange={(now) => setClosed({ ...closed, [path]: !now })}>
        <div className="shelf-row">
          <Collapsible.Trigger render={<Button size="sm" variant="ghost" className="fold" />}>
            <CaretRight size={10} weight="bold" className="caret" /><span>{nameOf(path)}</span>
            <span className="count">{objects.filter((i) => inside(i.folder, path)).length}</span>
          </Collapsible.Trigger>
          <FolderMenu path={path} organize={organize} />
        </div>
        <Collapsible.Panel className="shelf-inside">{level(path)}</Collapsible.Panel>
      </Collapsible.Root>
    </DropFolder>
  );
  const level = (path) => <>{folders.filter((f) => parentOf(f) === path).map(branch)}{list(objects.filter((i) => i.folder === path))}</>;
  return (
    <>
      <Sidebar.Header className="side-top open">
        <div className="side-title">
          <h2>Add object</h2>
          <IconButton id="new-folder" icon={FolderPlus} label="New folder" onClick={() => organize.ask({ kind: "new", folder: "" })} />
          <IconButton id="close-shelf" icon={X} label="Close" onClick={onClose} />
        </div>
        <SearchBar id="shelf-search" query={query} setQuery={setQuery} order={order} setOrder={setOrder} />
      </Sidebar.Header>
      <Sidebar.Content className="shelf-list">
        <DropFolder path="" onPrint={organize.drop} className="shelf-all">{words ? list(found) : level("")}</DropFolder>
        {loaded && !found.length && <p className="muted">{error || (words ? "Nothing matches." : "No objects yet.")}</p>}
      </Sidebar.Content>
      <Sidebar.Footer className="side-bottom">
        <Button id="shelf-import" size="sm" onClick={() => file.current.click()}>Import a file</Button>
        <input
          ref={file} type="file" accept=".3mf,.stl,.scad" multiple hidden
          onChange={async (event) => {
            const files = [...event.target.files];
            event.target.value = "";
            for (const slug of (await organize.bringIn(files, "")) || []) onAdd(slug);
          }}
        />
      </Sidebar.Footer>
      {organize.dialog}
    </>
  );
}

function Item({ item, onAdd }) {
  return (
    <li className="shelf-item" data-shelf={item.slug} title={`Drag “${item.name}” into the space, or onto a folder`} {...dragPrint(item)}>
      <span className="shelf-picture">{item.has_thumb && <img src={thumbUrl(item)} alt="" draggable={false} />}</span>
      <span className="shelf-name">{item.name}</span>
      <Button size="sm" variant="ghost" shape="square" icon={Plus} aria-label={`Add ${item.name}`} onClick={() => onAdd(item.slug)} />
    </li>
  );
}
