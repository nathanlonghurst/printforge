// The home page: a file list of spaces or objects on the left, pictures of everything on the right.
import { useEffect, useRef, useState } from "react";
import { Badge } from "@cloudflare/kumo/components/badge";
import { Button, LinkButton } from "@cloudflare/kumo/components/button";
import { Empty } from "@cloudflare/kumo/components/empty";
import { LayerCard } from "@cloudflare/kumo/components/layer-card";
import { Sidebar } from "@cloudflare/kumo/components/sidebar";
import { CaretRight } from "@phosphor-icons/react/dist/csr/CaretRight";
import { Cube } from "@phosphor-icons/react/dist/csr/Cube";
import { FolderPlus } from "@phosphor-icons/react/dist/csr/FolderPlus";
import { FolderSimple } from "@phosphor-icons/react/dist/csr/FolderSimple";
import { Plus } from "@phosphor-icons/react/dist/csr/Plus";
import { Stack } from "@phosphor-icons/react/dist/csr/Stack";
import { Trash } from "@phosphor-icons/react/dist/csr/Trash";
import { isFileDrag, pageUrl, sizeText, spaceCall } from "./api.js";
import { Back, IconButton, Logo, useToast } from "./bits.jsx";
import { DropFolder, FolderMenu, PrintTree, SearchBar, dragPrint, inside, matches, nameOf, parentOf, useLibrary, useOrder, useOrganize } from "./prints.jsx";
import { thumbUrl } from "./thumbs.js";

const VIEWS = { spaces: "Spaces", objects: "Objects", trash: "Trash" };
const isA = { spaces: (i) => i.kind === "space", objects: (i) => i.kind !== "space" };
const url = ({ view, folder }) => pageUrl("/", `${view ? `&view=${view}` : ""}${folder ? `&folder=${encodeURIComponent(folder)}` : ""}`);
const place = () => {
  const query = new URLSearchParams(window.location.search);
  return { view: query.get("view") in VIEWS ? query.get("view") : "", folder: query.get("folder") || "" };
};

function when(seconds) {
  const date = new Date(seconds * 1000);
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }) });
}

export function Home() {
  const [{ items, folders, trashed, home, loaded, error }, load] = useLibrary();
  const [at, setAt] = useState(place);
  const [query, setQuery] = useState("");
  const [order, setOrder, sorted] = useOrder();
  const [dropping, setDropping] = useState(false);
  const [making, setMaking] = useState(false);
  const toast = useToast();
  const search = useRef(null);
  const file = useRef(null);
  const { view, folder: here } = at;

  const go = (next, how = "pushState") => {
    setAt(next);
    if (next.folder !== here) setQuery("");
    window.history[how](null, "", url(next));
  };
  // A link that changes the page without loading it again.
  const link = (next) => ({
    href: url(next),
    draggable: false,
    onClick: (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey) return; // new tab or window
      event.preventDefault();
      go(next);
    },
  });
  const organize = useOrganize({
    items, folders, load, toast,
    onFolder: (old, now) => inside(here, old) && old && go({ view, folder: old === here || parentOf(old) !== now ? now + here.slice(old.length) : now }, "replaceState"),
  });
  useEffect(() => {
    document.title = "PrintForge";
    const back = () => { setAt(place()); setQuery(""); };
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
    if (loaded && here && !folders.includes(here)) setAt({ view, folder: parentOf(here) });
  }, [folders, here, loaded, view]);

  useEffect(() => { // something was deleted on its own page: say so here, where it can be undone
    const query = new URLSearchParams(window.location.search);
    const one = trashed?.find((t) => t.id === query.get("trashed"));
    if (!one) return;
    window.history.replaceState(null, "", url(at));
    toast(`Moved “${one.name}” to the trash.`, { undo: () => organize.putBack(one) });
  }, [trashed]);

  const newSpace = async () => {
    setMaking(true);
    try {
      window.location.href = pageUrl(`/m/${(await spaceCall("new", { name: "Space", objects: [], folder: here })).slug}`);
    } catch (e) {
      toast(e.message);
      setMaking(false);
    }
  };
  const bringIn = async (files) => {
    const added = await organize.bringIn(files, here);
    if (added?.length === 1) window.location.href = pageUrl(`/m/${added[0]}`);
    else if (added?.length) toast(`Imported ${added.length} files.`);
  };

  const words = query.trim();
  const kinds = ["spaces", "objects"];
  const listed = isA[view] ? sorted(items.filter((i) => isA[view](i) && (!words || matches(i, words)))) : [];
  const found = sorted(items.filter((i) => (words ? matches(i, words) : i.folder === here)));
  const shown = Object.fromEntries(kinds.map((k) => [k, found.filter(isA[k])]));
  const tiles = folders.filter((f) => (words ? nameOf(f).toLowerCase().includes(words.toLowerCase()) : parentOf(f) === here));
  const nothing = loaded && !tiles.length && kinds.every((k) => !shown[k].length);
  return (
    <div
      id="app" className={dropping ? "library dropping" : "library"}
      onDragOver={(e) => { if (isFileDrag(e)) { e.preventDefault(); setDropping(true); } }}
      onDragLeave={(e) => !e.relatedTarget && setDropping(false)}
      onDrop={(e) => { if (isFileDrag(e)) { e.preventDefault(); setDropping(false); bringIn([...e.dataTransfer.files]); } }}
    >
      <header id="topbar">
        <Logo href={url({})} />
        <div className="topbar-right">
          <SearchBar id="search" inputRef={search} query={query} setQuery={setQuery} order={order} setOrder={setOrder} />
        </div>
      </header>
      <Sidebar.Provider contained open collapsible="none" mobileBreakpoint={1} className="layout">
        <Sidebar id="home-side" aria-label="Your prints">
          <Sidebar.Header className="side-top two">
            <Button id="new-space" size="sm" variant="primary" icon={Plus} loading={making} onClick={newSpace}>Add space</Button>
            <Button id="new-folder" size="sm" icon={FolderPlus} onClick={() => organize.ask({ kind: "new", folder: here })}>Add folder</Button>
          </Sidebar.Header>
          {view ? (
            <Sidebar.Content key={view} className="shelf-list">
              <div className="side-title">
                <Back id="side-back" label="Back to Spaces and Objects" onClick={() => go({ view: "", folder: here })} />
                <h2>{VIEWS[view]}</h2>
              </div>
              {view === "trash" ? (
                <ul id="trash-list">
                  {trashed?.map((one) => (
                    <li key={one.id} className="side-row" data-trashed={one.id}>
                      <span className="shelf-name" title={one.name}>{one.name}</span>
                      <Button size="sm" variant="ghost" className="put-back" onClick={() => organize.putBack(one)}>Put back</Button>
                    </li>
                  ))}
                  {loaded && !trashed?.length && <li className="muted">The trash is empty.</li>}
                </ul>
              ) : <DropFolder path="" onPrint={organize.drop} className="shelf-all" id="explorer">
                <PrintTree items={listed} folders={folders} flat={Boolean(words)} organize={organize} row={(i) => <Title key={i.slug} item={i} organize={organize} />} />
                {loaded && !listed.length && <p className="muted">{words ? "Nothing matches." : `No ${view} yet.`}</p>}
              </DropFolder>}
            </Sidebar.Content>
          ) : (
            <Sidebar.Content>
              {here && (
                <div className="side-title">
                  <Back onClick={() => go({ view, folder: parentOf(here) })} />
                  <h2>{nameOf(here)}</h2>
                </div>
              )}
              <Sidebar.Menu>
                {[["spaces", Stack], ["objects", Cube]].map(([key, Picture]) => (
                  <Sidebar.MenuButton key={key} icon={Picture} data-view-link={key} {...link({ view: key, folder: here })}>
                    {VIEWS[key]}<span className="count">{items.filter(isA[key]).length}</span><CaretRight size={12} className="muted" />
                  </Sidebar.MenuButton>
                ))}
              </Sidebar.Menu>
            </Sidebar.Content>
          )}
          <Sidebar.Footer className="side-bottom">
            <Button id="import-btn" size="sm" title="Add a 3MF, STL or SCAD file. You can also drop it on this page." onClick={() => file.current.click()}>Import a file</Button>
            {trashed && (
              <DropFolder path="" onPrint={(slug) => organize.trash(items.find((i) => i.slug === slug))}>
                <IconButton id="open-trash" icon={Trash} label="Trash" tip="Trash. Drag something here to delete it." aria-pressed={view === "trash"} onClick={() => go({ view: view === "trash" ? "" : "trash", folder: here })} />
              </DropFolder>
            )}
            <input ref={file} type="file" accept=".3mf,.stl,.scad" multiple hidden onChange={(e) => { bringIn([...e.target.files]); e.target.value = ""; }} />
          </Sidebar.Footer>
        </Sidebar>
        <main id="library">
          {here && !words && (
            <div id="folder-bar">
              <p className="mono">{home}/{here}</p>
              <FolderMenu path={here} organize={organize} className="always" />
            </div>
          )}
          {tiles.length > 0 && (
            <div id="folders">
              {tiles.map((path) => (
                <DropFolder key={path} path={path} onPrint={organize.drop}>
                  <LayerCard className="folder" data-folder={path} render={<a {...link({ view, folder: path })} />}>
                    <FolderSimple size={16} /><span className="folder-name">{nameOf(path)}</span><span className="muted">{items.filter((i) => inside(i.folder, path)).length}</span>
                  </LayerCard>
                </DropFolder>
              ))}
            </div>
          )}
          {!here && !words && items.length > 0 && !shown.spaces.length && (
            <section data-section="spaces">
              <h2 className="section-name">Spaces</h2>
              <p className="muted">No spaces here yet. A space holds several objects, placed together.</p>
            </section>
          )}
          {kinds.map((kind) => shown[kind].length > 0 && (
            <section key={kind} data-section={kind}>
              <h2 className="section-name">{VIEWS[kind]}</h2>
              <div className="grid">
                {shown[kind].map((item) => <Card key={item.slug} item={item} where={words && item.folder !== here} organize={organize} />)}
              </div>
            </section>
          ))}
          {nothing && (
            <Empty
              title={error ? "Can't load your prints" : words ? "Nothing matches" : here ? "This folder is empty" : "No prints yet"}
              description={error || (words ? "Try another word." : here ? "Drag prints onto it, or drop a file here to import it." : "Ask your AI app to design something, or drop a 3MF, STL or SCAD file here.")}
            />
          )}
        </main>
      </Sidebar.Provider>
      {organize.dialog}
    </div>
  );
}

const Title = ({ item, organize }) => ( // `from` brings the back arrow to this list again
  <li className="side-row"><LinkButton size="sm" variant="ghost" className="fold side-print" data-title={item.slug} title={item.name} href={pageUrl(`/m/${item.slug}`, `&from=${item.kind === "space" ? "spaces" : "objects"}`)} {...dragPrint(item)}><span>{item.name}</span></LinkButton><IconButton size="xs" icon={Trash} className="side-trash" tip="Move to trash" label={`Delete ${item.name}`} onClick={() => organize.trash(item)} /></li>
);

function Card({ item, where, organize }) {
  const Picture = item.kind === "space" ? Stack : Cube;
  return (
    <LayerCard className="print" data-slug={item.slug} render={<article />}>
      <a className="print-link" href={pageUrl(`/m/${item.slug}`)} {...dragPrint(item)}>
        <div className="print-picture">
          {item.has_thumb ? <img src={thumbUrl(item)} alt="" draggable={false} /> : <Picture size={32} />}
          {item.kind === "imported" && <Badge variant="outline" className="tag">Imported</Badge>}
        </div>
        <h3 title={item.name}>{item.name}</h3>
        <p className="print-meta mono">{[sizeText(item.size_mm), when(item.updated)].filter(Boolean).join(" · ")}</p>
        {where && <p className="print-where">In {item.folder || "All prints"}</p>}
        {item.description && <p className="print-about">{item.description}</p>}
      </a>
      <div className="print-buttons">
        <IconButton variant="secondary" icon={FolderSimple} className="move-btn" tip="Move to a folder" label={`Move ${item.name} to a folder`} onClick={() => organize.ask({ kind: "move", item })} />
        <IconButton variant="secondary" icon={Trash} className="trash-btn" tip="Move to trash" label={`Move ${item.name} to trash`} onClick={() => organize.trash(item)} />
      </div>
    </LayerCard>
  );
}
