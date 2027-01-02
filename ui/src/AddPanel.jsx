// The editor's left sidebar. First the name and, in a space, "Add object"; then your objects, in
// your folders, to drag into the space or add with +.
import { useRef, useState } from "react";
import { Button } from "@cloudflare/kumo/components/button";
import { Sidebar } from "@cloudflare/kumo/components/sidebar";
import { FolderPlus } from "@phosphor-icons/react/dist/csr/FolderPlus";
import { PencilSimple } from "@phosphor-icons/react/dist/csr/PencilSimple";
import { Plus } from "@phosphor-icons/react/dist/csr/Plus";
import { Trash } from "@phosphor-icons/react/dist/csr/Trash";
import { Back, IconButton } from "./bits.jsx";
import { DropFolder, PrintTree, SearchBar, dragPrint, matches, useLibrary, useOrder, useOrganize } from "./prints.jsx";
import { thumbUrl } from "./thumbs.js";

export function AddPanel({ name, space, back, rename, trash, open, setOpen, onAdd, toast }) {
  return (
    <Sidebar id="shelf" aria-label="Add objects">
      {open ? <Objects onAdd={onAdd} toast={toast} onClose={() => setOpen(false)} /> : (
        <Sidebar.Header className="side-top open">
          <div className="side-title">
            <Back onClick={back} />
            <h2 id="model-name" title={name}>{name}</h2>
            {rename && <IconButton id="rename" icon={PencilSimple} label="Rename" onClick={rename} />}
            {name && <IconButton id="trash-this" icon={Trash} label={space ? "Delete this space" : "Delete this object"} onClick={trash} />}
          </div>
          {space && <Button id="add-object" size="sm" icon={Plus} onClick={() => setOpen(true)}>Add object</Button>}
        </Sidebar.Header>
      )}
    </Sidebar>
  );
}

function Objects({ onAdd, toast, onClose }) {
  const [{ items, folders, loaded, error }, load] = useLibrary();
  const [query, setQuery] = useState("");
  const [order, setOrder, sorted] = useOrder();
  const organize = useOrganize({ items, folders, load, toast });
  const file = useRef(null);
  const objects = sorted(items.filter((i) => i.kind !== "space"));
  const words = query.trim();
  const found = words ? objects.filter((i) => matches(i, words)) : objects;

  return (
    <>
      <Sidebar.Header className="side-top open">
        <div className="side-title">
          <Back id="close-shelf" label="Back" onClick={onClose} />
          <h2>Add object</h2>
          <IconButton id="new-folder" icon={FolderPlus} label="New folder" onClick={() => organize.ask({ kind: "new", folder: "" })} />
        </div>
        <SearchBar id="shelf-search" query={query} setQuery={setQuery} order={order} setOrder={setOrder} />
      </Sidebar.Header>
      <Sidebar.Content className="shelf-list">
        <DropFolder path="" onPrint={organize.drop} className="shelf-all"><PrintTree items={found} folders={folders} flat={Boolean(words)} organize={organize} row={(i) => <Item key={i.slug} item={i} onAdd={onAdd} />} /></DropFolder>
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
