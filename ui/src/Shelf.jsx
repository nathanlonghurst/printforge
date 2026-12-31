// The left sidebar: every print, to drag into the space or add with +.
import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@cloudflare/kumo/components/button";
import { Collapsible } from "@cloudflare/kumo/components/collapsible";
import { Input } from "@cloudflare/kumo/components/input";
import { CaretRight } from "@phosphor-icons/react/dist/csr/CaretRight";
import { Plus } from "@phosphor-icons/react/dist/csr/Plus";
import { DRAG_TYPE, api, importFile } from "./api.js";
import { takePictures, thumbUrl } from "./thumbs.js";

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

export const matches = (item, query) => {
  const text = [item.name, item.slug, item.description, ...item.tags, item.kind, item.folder].join(" ").toLowerCase();
  return query.toLowerCase().split(/\s+/).every((word) => text.includes(word));
};

export const dragPrint = (item) => ({
  draggable: true,
  onDragStart: (event) => {
    event.dataTransfer.setData(DRAG_TYPE, item.slug);
    event.dataTransfer.effectAllowed = "copyMove";
    document.body.classList.add("moving");
  },
  onDragEnd: () => document.body.classList.remove("moving"),
});

function Item({ item, onAdd }) {
  return (
    <li className="shelf-item" data-shelf={item.slug} title={`Drag “${item.name}” into the space`} {...dragPrint(item)}>
      <span className="shelf-picture">{item.has_thumb && <img src={thumbUrl(item)} alt="" draggable={false} />}</span>
      <span className="shelf-name">{item.name}</span>
      <Button size="sm" variant="ghost" shape="square" icon={Plus} aria-label={`Add ${item.name}`} onClick={() => onAdd(item.slug)} />
    </li>
  );
}

export function Shelf({ onAdd, toast }) {
  const [{ items, folders, loaded, error }, load] = useLibrary();
  const [query, setQuery] = useState("");
  const [closed, setClosed] = useState({});
  const file = useRef(null);
  const found = query.trim() ? items.filter((i) => matches(i, query)) : items;
  const list = (these) => <ul>{these.map((i) => <Item key={i.slug} item={i} onAdd={onAdd} />)}</ul>;
  return (
    <aside id="shelf" aria-label="Your prints">
      <div className="shelf-top">
        <Input id="shelf-search" size="sm" type="search" placeholder="Search your prints" aria-label="Search your prints" autoComplete="off" value={query} onChange={(e) => setQuery(e.target.value)} />
      </div>
      <div className="shelf-list">
        {query.trim() ? list(found) : (
          <>
            {folders.filter((f) => items.some((i) => i.folder === f)).map((f) => (
              <Collapsible.Root key={f} open={!closed[f]} onOpenChange={(open) => setClosed({ ...closed, [f]: !open })}>
                <Collapsible.Trigger render={<button type="button" className="shelf-folder" />}>
                  <CaretRight size={10} weight="bold" className="caret" /><span>{f.replaceAll("/", " / ")}</span>
                </Collapsible.Trigger>
                <Collapsible.Panel>{list(items.filter((i) => i.folder === f))}</Collapsible.Panel>
              </Collapsible.Root>
            ))}
            {list(items.filter((i) => !i.folder))}
          </>
        )}
        {loaded && !found.length && <p className="muted">{error || (query ? "Nothing matches." : "No prints yet.")}</p>}
      </div>
      <div className="shelf-bottom">
        <Button id="shelf-import" size="sm" onClick={() => file.current.click()}>Import a file</Button>
        <input
          ref={file} type="file" accept=".3mf,.stl,.scad" multiple hidden
          onChange={async (event) => {
            const files = [...event.target.files];
            event.target.value = "";
            for (const one of files) {
              toast(`Importing “${one.name}”…`, { stay: true });
              try {
                const slug = await importFile(one);
                await load();
                await onAdd(slug);
                toast("");
              } catch (e) {
                toast(e.message);
              }
            }
          }}
        />
      </div>
    </aside>
  );
}
