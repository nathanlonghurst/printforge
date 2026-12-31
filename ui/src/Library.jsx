// The library page: every print, in real folders, with search.
import { useEffect, useRef, useState } from "react";
import { Button } from "@cloudflare/kumo/components/button";
import { Input } from "@cloudflare/kumo/components/input";
import { Select } from "@cloudflare/kumo/components/select";
import { FolderSimple } from "@phosphor-icons/react/dist/csr/FolderSimple";
import { Trash } from "@phosphor-icons/react/dist/csr/Trash";
import { DRAG_TYPE, importFile, isFileDrag, pageUrl, post, sizeText } from "./api.js";
import { FormDialog, Logo, useToast } from "./bits.jsx";
import { dragPrint, matches, useLibrary } from "./Shelf.jsx";
import { thumbUrl } from "./thumbs.js";

const NEW = "\n"; // no folder can have this name
const parentOf = (path) => path.split("/").slice(0, -1).join("/");
const nameOf = (path) => path.split("/").pop() || "Your prints";
const inside = (path, folder) => !folder || path === folder || path.startsWith(`${folder}/`);
const folderUrl = (path) => pageUrl("/", path ? `&folder=${encodeURIComponent(path)}` : "");
const folderInUrl = () => new URLSearchParams(window.location.search).get("folder") || "";
const plural = (n) => `${n} ${n === 1 ? "print" : "prints"}`;
const folderCall = async (action, body) => (await (await post(`/api/folders/${action}`, body)).json()).folder;

function when(seconds) {
  const date = new Date(seconds * 1000);
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }) });
}

export function Library() {
  const [{ items, folders, home, loaded, error }, load] = useLibrary();
  const [here, setHere] = useState(folderInUrl); // the open folder, "" = top
  const [query, setQuery] = useState("");
  const [dialog, setDialog] = useState(null);
  const [dropping, setDropping] = useState(false);
  const [toast, toastNode] = useToast();
  const search = useRef(null);
  const file = useRef(null);
  const searching = Boolean(query.trim());

  const open = (path, push = true) => {
    setHere(path);
    setQuery("");
    if (push) window.history.pushState(null, "", folderUrl(path));
  };
  useEffect(() => {
    document.title = "Your prints – PrintForge";
    const back = () => open(folderInUrl(), false);
    const slash = (event) => {
      if (event.key !== "/" || event.target.closest("input, [role=dialog]")) return;
      event.preventDefault();
      search.current?.focus();
    };
    window.addEventListener("popstate", back);
    window.addEventListener("keydown", slash);
    return () => { window.removeEventListener("popstate", back); window.removeEventListener("keydown", slash); };
  }, []);
  useEffect(() => { // it was moved or renamed on disk
    if (loaded && here && !folders.includes(here)) setHere(parentOf(here));
  }, [folders, here, loaded]);

  const move = async (item, folder) => {
    if (item.folder === folder) return;
    await folderCall("move", { slug: item.slug, folder });
    document.body.classList.remove("moving");
    await load();
    toast(`Moved “${item.name}” to ${nameOf(folder)}.`, {
      undo: () => folderCall("move", { slug: item.slug, folder: item.folder }).then(() => toast(`Moved “${item.name}” back.`), (e) => toast(e.message)).then(load),
    });
  };
  const trash = async (item) => {
    try {
      const { trash_id: id } = await (await post(`/api/m/${item.slug}/trash`, {})).json();
      await load();
      toast(`Moved “${item.name}” to the trash.`, {
        undo: () => post(`/api/trash/${id}/restore`, {}).then(() => toast(`Put “${item.name}” back.`), (e) => toast(e.message)).then(load),
      });
    } catch (e) {
      toast(e.message);
    }
  };
  const bringIn = async (files) => {
    const added = [];
    for (const one of files) {
      toast(`Importing “${one.name}”…`, { stay: true });
      try {
        added.push(await importFile(one, here));
      } catch (e) {
        await load();
        return toast(e.message);
      }
    }
    if (added.length === 1) window.location.href = pageUrl(`/m/${added[0]}`);
    else if (added.length) { await load(); toast(`Imported ${added.length} files.`); }
  };
  const removeFolder = async () => {
    try {
      const up = await folderCall("remove", { folder: here });
      window.history.replaceState(null, "", folderUrl(up));
      setHere(up);
      await load();
      toast(`Removed the folder “${nameOf(here)}”. Anything inside moved to ${nameOf(up)}.`);
    } catch (e) {
      toast(e.message);
    }
  };

  const shown = searching ? items.filter((i) => matches(i, query)) : items.filter((i) => i.folder === here);
  const tiles = folders.filter((f) => (searching ? nameOf(f).toLowerCase().includes(query.trim().toLowerCase()) : parentOf(f) === here));
  const link = (path, props) => <FolderLink key={path} path={path} open={open} onPrint={(slug) => move(items.find((i) => i.slug === slug), path).catch((e) => toast(e.message))} {...props} />;
  const steps = here ? here.split("/") : [];
  return (
    <div
      id="app" className={dropping ? "library dropping" : "library"}
      onDragOver={(e) => { if (isFileDrag(e)) { e.preventDefault(); setDropping(true); } }}
      onDragLeave={(e) => !e.relatedTarget && setDropping(false)}
      onDrop={(e) => { if (isFileDrag(e)) { e.preventDefault(); setDropping(false); bringIn([...e.dataTransfer.files]); } }}
    >
      <header id="topbar">
        <span className="brand"><Logo /><span className="brand-name">PrintForge</span></span>
        <span className="slash" aria-hidden="true">/</span>
        <nav id="crumbs" aria-label="Folder">
          {link("", { className: "crumb", current: !here, children: "Your prints" })}
          {steps.map((step, i) => {
            const path = steps.slice(0, i + 1).join("/");
            return [<span key={`${path}/`} className="slash">/</span>, link(path, { className: "crumb", current: path === here, children: step })];
          })}
        </nav>
        {items.length > 0 && <span id="count" className="muted">{searching ? `${shown.length} of ` : ""}{plural(items.length)}</span>}
        <div className="topbar-right">
          <Button id="new-space" size="sm" variant="primary" onClick={() => { window.location.href = pageUrl("/space"); }}>New space</Button>
          <Button id="new-folder" size="sm" onClick={() => setDialog({ kind: "new" })}>New folder</Button>
          <Button id="import-btn" size="sm" title="Add a 3MF, STL or SCAD file. You can also drop it on this page." onClick={() => file.current.click()}>Import</Button>
          <input ref={file} type="file" accept=".3mf,.stl,.scad" multiple hidden onChange={(e) => { bringIn([...e.target.files]); e.target.value = ""; }} />
          <Input ref={search} id="search" size="sm" type="search" placeholder="Search" aria-label="Search your prints" autoComplete="off" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
      </header>
      <main id="library">
        {here && !searching && (
          <div id="folder-bar">
            <p className="mono">{home}/{here}</p>
            <Button id="rename-folder" size="sm" variant="ghost" onClick={() => setDialog({ kind: "rename" })}>Rename</Button>
            <Button id="remove-folder" size="sm" variant="ghost" title="The prints inside are kept" onClick={removeFolder}>Remove folder</Button>
          </div>
        )}
        {tiles.length > 0 && (
          <div id="folders">
            {tiles.map((path) => link(path, {
              className: "folder", "data-folder": path,
              children: <><FolderSimple size={16} /><span className="folder-name">{nameOf(path)}</span><span className="muted">{items.filter((i) => inside(i.folder, path)).length}</span></>,
            }))}
          </div>
        )}
        <div id="grid">
          {shown.map((item) => (
            <article className="print" key={item.slug} data-slug={item.slug}>
              <a className="print-link" href={pageUrl(`/m/${item.slug}`)} {...dragPrint(item)}>
                <div className="print-picture">
                  {item.has_thumb && <img src={thumbUrl(item)} alt="" />}
                  {item.kind !== "model" && <span className="tag">{item.kind === "space" ? "Space" : "Imported"}</span>}
                </div>
                <h2 title={item.name}>{item.name}</h2>
                <p className="print-meta mono">{[sizeText(item.size_mm), when(item.updated)].filter(Boolean).join(" · ")}</p>
                {searching && item.folder !== here && <p className="print-where">In {item.folder || "Your prints"}</p>}
                {item.description && <p className="print-about">{item.description}</p>}
              </a>
              <div className="print-buttons">
                <Button size="sm" shape="square" icon={FolderSimple} className="move-btn" title="Move to a folder" aria-label={`Move ${item.name} to a folder`} onClick={() => setDialog({ kind: "move", item })} />
                <Button size="sm" shape="square" icon={Trash} className="trash-btn" title="Move to trash" aria-label={`Move ${item.name} to trash`} onClick={() => trash(item)} />
              </div>
            </article>
          ))}
        </div>
        {loaded && !shown.length && !tiles.length && (
          <div id="empty">
            <h2>{error ? "Can't load your prints" : searching ? "Nothing matches" : here ? "This folder is empty" : "No prints yet"}</h2>
            <p className="muted">{error || (searching ? "Try another word." : here ? "Go back to your prints and drag some onto it, or drop a file here to import it." : "Ask your AI app to design something, or drop a 3MF, STL or SCAD file here.")}</p>
          </div>
        )}
      </main>
      {dialog && (
        <FolderDialog
          {...dialog} here={here} folders={folders} onClose={() => setDialog(null)}
          submit={async ({ name, target }) => {
            if (dialog.kind === "new") {
              await folderCall("create", { folder: here, name });
              setQuery("");
            } else if (dialog.kind === "rename") {
              const path = await folderCall("rename", { folder: here, name });
              window.history.replaceState(null, "", folderUrl(path));
              await load();
              setHere(path);
              return;
            } else await move(dialog.item, target === NEW ? await folderCall("create", { name }) : target);
            await load();
          }}
        />
      )}
      {toastNode}
    </div>
  );
}

// A link to a folder that prints can be dropped on.
function FolderLink({ path, open, onPrint, current, className, children, ...rest }) {
  const [over, setOver] = useState(false);
  const accepts = (event) => event.dataTransfer.types.includes(DRAG_TYPE);
  return (
    <a
      {...rest} href={folderUrl(path)} draggable={false} aria-current={current ? "page" : undefined} className={over ? `${className} over` : className}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey) return; // new tab or window
        event.preventDefault();
        open(path);
      }}
      onDragOver={(event) => { if (accepts(event)) { event.preventDefault(); setOver(true); } }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => {
        if (!accepts(event)) return;
        event.preventDefault();
        setOver(false);
        onPrint(event.dataTransfer.getData(DRAG_TYPE));
      }}
    >{children}</a>
  );
}

function FolderDialog({ kind, item, here, folders, onClose, submit }) {
  const [name, setName] = useState(kind === "rename" ? nameOf(here) : "");
  const [target, setTarget] = useState(kind === "move" ? (folders.length ? item.folder : NEW) : "");
  const title = { new: here ? `New folder in ${nameOf(here)}` : "New folder", rename: "Rename folder", move: `Move “${item?.name}”` }[kind];
  return (
    <FormDialog title={title} ok={{ new: "Create", rename: "Rename", move: "Move" }[kind]} onClose={onClose} submit={() => submit({ name, target })}>
      {kind === "move" && (
        <Select
          id="dialog-folder" aria-label="Folder" value={target} onValueChange={(v) => v !== null && setTarget(v)}
          items={[{ value: "", label: "Your prints" }, ...folders.map((f) => ({ value: f, label: f.replaceAll("/", " / ") })), { value: NEW, label: "New folder…" }]}
        />
      )}
      {(kind !== "move" || target === NEW) && (
        <Input id="dialog-name" aria-label="Folder name" placeholder="Folder name" maxLength={60} autoFocus autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />
      )}
    </FormDialog>
  );
}
