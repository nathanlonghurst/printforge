// The space: one print, or several placed together.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@cloudflare/kumo/components/button";
import { Collapsible } from "@cloudflare/kumo/components/collapsible";
import { DropdownMenu } from "@cloudflare/kumo/components/dropdown";
import { Input, InputArea } from "@cloudflare/kumo/components/input";
import { Select } from "@cloudflare/kumo/components/select";
import { ArrowsClockwise } from "@phosphor-icons/react/dist/csr/ArrowsClockwise";
import { ArrowsOutCardinal } from "@phosphor-icons/react/dist/csr/ArrowsOutCardinal";
import { CaretRight } from "@phosphor-icons/react/dist/csr/CaretRight";
import { Copy } from "@phosphor-icons/react/dist/csr/Copy";
import { DownloadSimple } from "@phosphor-icons/react/dist/csr/DownloadSimple";
import { SidebarSimple } from "@phosphor-icons/react/dist/csr/SidebarSimple";
import { Trash } from "@phosphor-icons/react/dist/csr/Trash";
import { DRAG_TYPE, api, importFile, isFileDrag, pageUrl, post, sizeText, token } from "./api.js";
import { FormDialog, Logo, useToast } from "./bits.jsx";
import { cssVar, unpack } from "./mesh.js";
import { Draft, Settings, readNumber, useDark } from "./Settings.jsx";
import { Shelf } from "./Shelf.jsx";
import { Stage } from "./Stage.js";

const HOME = { x: 0, y: 0, z: 0, rx: 0, ry: 0, rz: 0 };
const PLACE = Object.keys(HOME);
const GAP = 10; // mm between prints added with the + button
const pick = (from, keys) => Object.fromEntries(keys.map((k) => [k, from[k]]));
const same = (a, b) => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort());
const payload = (o) => ({ slug: o.slug, values: changedValues(o, o.defaults), colors: o.colors, ...(o.item ? { item: o.item } : {}), ...pick(o, PLACE) });
const changedValues = (o, base) => Object.fromEntries(Object.entries(o.values).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(base[k])));
const isTurned = (o) => Boolean(o.rx || o.ry || o.rz);
const show = (v) => (Array.isArray(v) ? `[${v.join(", ")}]` : typeof v === "string" ? `"${v}"` : String(v));

export function Editor({ slug }) {
  const [objects, setObjects] = useState([]);
  const [selected, setSelected] = useState(null);
  const [tool, setTool] = useState("translate");
  const [opened, setOpened] = useState({ slug, name: slug ? "" : "New space", space: !slug, version: null });
  const [saved, setSaved] = useState("[]"); // the space as last saved
  const [saving, setSaving] = useState(false);
  const [naming, setNaming] = useState(false);
  const [size, setSize] = useState(null);
  const [problem, setProblem] = useState("");
  const [left, setLeft] = useState(window.innerWidth > 760);
  const [right, setRight] = useState(true);
  const [dropping, setDropping] = useState(false);
  const [toast, toastNode] = useToast();
  const dark = useDark();

  const pane = useRef(null);
  const stage = useRef(null);
  const now = useRef([]); // the same objects, readable from anywhere without waiting for a redraw
  const undo = useRef([]);
  const timers = useRef({});
  const turns = useRef({}); // id -> number of the latest build
  const nextId = useRef(1);
  const byHand = useRef(null); // the objects before the drag in progress

  const commit = useCallback((next) => {
    now.current = next;
    setObjects(next);
  }, []);
  const patch = useCallback((id, change) => commit(now.current.map((o) => (o.id === id ? { ...o, ...change } : o))), [commit]);
  const find = (id) => now.current.find((o) => o.id === id);
  const remember = useCallback((before = now.current) => {
    undo.current = [...undo.current.slice(-49), before];
  }, []);
  const measure = useCallback(() => {
    const box = stage.current?.bounds();
    setSize(box && !box.isEmpty() ? { x: box.max.x - box.min.x, y: box.max.y - box.min.y, z: box.max.z - box.min.z } : null);
  }, []);

  // ---- building one print ------------------------------------------------
  const build = useCallback(async (id) => {
    const object = find(id);
    if (!object) return;
    const turn = (turns.current[id] = (turns.current[id] || 0) + 1);
    patch(id, { busy: true });
    try {
      const res = await post(`/api/m/${object.slug}/render`, { values: object.values });
      const full = unpack(await res.arrayBuffer());
      const current = find(id);
      if (!current || turn !== turns.current[id]) return; // removed, or a newer build is on its way
      const items = [...new Set(full.parts.map((p) => p.item).filter(Boolean))];
      const first = !stage.current.objects.size;
      let place = pick(current, PLACE);
      if (current.target) place = settle(current, full);
      stage.current.show(id, full, current.item, current.colors, place);
      patch(id, {
        ...place, target: null, busy: false, problems: null, items: items.length > 1 ? items : [],
        fileColors: colorsOf(full, current.item), box: stage.current.objects.get(id).box,
      });
      if (first) stage.current.view();
      measure();
    } catch (error) {
      if (turn === turns.current[id]) patch(id, { busy: false, problems: error.problems || [error.message] });
    }
  }, [patch, measure]);

  // A print that was just added: stand it where it was dropped, or beside the others.
  function settle(object, full) {
    const box = full.box;
    const mid = { x: (box.min.x + box.max.x) / 2, y: (box.min.y + box.max.y) / 2 };
    let at = object.target;
    if (at === "beside") {
      const taken = stage.current.bounds();
      at = taken.isEmpty() ? { x: 0, y: 0, z: 0 } : { x: Math.ceil(taken.max.x + GAP + (box.max.x - box.min.x) / 2), y: Math.round((taken.min.y + taken.max.y) / 2), z: 0 };
    }
    const tidy = (n) => Math.round(n * 1000) / 1000 || 0;
    return { ...HOME, x: tidy(at.x - mid.x), y: tidy(at.y - mid.y), z: tidy(at.z - box.min.z) };
  }

  const later = useCallback((id) => {
    clearTimeout(timers.current[id]);
    timers.current[id] = setTimeout(() => build(id), 300);
  }, [build]);

  // ---- adding and removing -----------------------------------------------
  const load = useCallback(async (which) => {
    const res = await api(`/api/m/${which}`);
    if (!res.ok) throw new Error(`“${which}” is not in your library any more.`);
    return res.json();
  }, []);

  const add = useCallback(async (which, { target = "beside", from = {}, quiet } = {}) => {
    const meta = await load(which);
    if (meta.space) { // a space inside a space: its prints join this one, in the same arrangement
      const ids = [];
      const shift = target === "beside" ? besideShift() : target;
      for (const one of meta.space) {
        ids.push(...(await add(one.slug, { target: null, from: { ...one, x: one.x + shift.x, y: one.y + shift.y, z: one.z + (shift.z || 0) }, quiet: true })));
      }
      return ids;
    }
    if (!quiet) remember();
    const id = `o${nextId.current++}`;
    const object = {
      id, slug: which, name: meta.name, kind: meta.kind, version: meta.version, parameters: meta.parameters,
      defaults: meta.values, values: { ...meta.values, ...pickKnown(from.values, meta.values) },
      savedColors: meta.colors, colors: from.colors || meta.colors, item: from.item || "", items: [],
      ...pick({ ...HOME, ...from }, PLACE), target, open: true, busy: true, problems: null, fileColors: [],
    };
    commit([...now.current.map((o) => (quiet ? o : { ...o, open: false })), object]); // the others fold away
    await build(id);
    return [id];
  }, [load, build, commit, remember]);

  function besideShift() {
    const taken = stage.current.bounds();
    return taken.isEmpty() ? { x: 0, y: 0 } : { x: Math.ceil(taken.max.x + GAP), y: 0 };
  }

  const addHere = useCallback(async (which, target) => {
    try {
      const ids = await add(which, { target });
      setSelected(ids.length === 1 ? ids[0] : null);
      if (target === "beside" && now.current.length > 1) stage.current.view();
    } catch (error) {
      toast(error.message);
    }
  }, [add, toast]);

  const remove = useCallback((id) => {
    remember();
    commit(now.current.filter((o) => o.id !== id));
    stage.current.remove(id);
    setSelected((s) => (s === id ? null : s));
    measure();
  }, [commit, measure, remember]);

  const duplicate = useCallback(async (id) => {
    const object = find(id);
    const box = stage.current.bounds(id);
    const [copy] = await add(object.slug, { target: null, from: { ...payload(object), values: object.values, x: Math.round(object.x + (box.max.x - box.min.x) + GAP) } });
    setSelected(copy);
  }, [add]);

  const move = useCallback((id, place, done = true) => {
    if (done) {
      if (byHand.current) remember(byHand.current);
      else remember();
      byHand.current = null;
      stage.current.place(id, place);
      measure();
    } else {
      byHand.current ??= now.current;
    }
    patch(id, place);
  }, [measure, patch, remember]);

  const stepBack = useCallback(async () => {
    const before = undo.current.pop();
    if (!before) return;
    const old = new Map(now.current.map((o) => [o.id, o]));
    commit(before);
    for (const id of stage.current.objects.keys()) if (!before.some((o) => o.id === id)) stage.current.remove(id);
    for (const o of before) {
      const was = old.get(o.id);
      if (was && was.item === o.item && same(was.values, o.values)) {
        stage.current.place(o.id, o);
        stage.current.paint(o.id, o.colors);
      } else await build(o.id);
    }
    setSelected((s) => (before.some((o) => o.id === s) ? s : null));
    measure();
  }, [build, commit, measure]);

  // ---- first load ----------------------------------------------------------
  useEffect(() => {
    const handlers = { onSelect: setSelected, onMove: (...args) => moveRef.current(...args) };
    stage.current = new Stage(pane.current, handlers);
    (async () => {
      if (!token) return setProblem("This link is missing its key. Open the page again from your AI app or with “printforge library”.");
      if (!slug) return;
      try {
        const meta = await load(slug);
        document.title = `${meta.name} – PrintForge`;
        setOpened({ slug, name: meta.name, space: Boolean(meta.space), version: meta.version });
        if (meta.space) {
          for (const one of meta.space) await add(one.slug, { target: null, from: one, quiet: true });
          commit(now.current.map((o) => ({ ...o, open: false })));
          setSaved(JSON.stringify(now.current.map(payload)));
        } else await add(slug, { target: { x: 0, y: 0, z: 0 }, quiet: true });
        stage.current.view();
      } catch (error) {
        setProblem(error.message);
      }
    })();
    return () => stage.current.destroy();
  }, []); // eslint-disable-line
  const moveRef = useRef(move);
  moveRef.current = move;

  useEffect(() => { stage.current.select(selected); }, [selected]);
  useEffect(() => { stage.current.tool(tool); }, [tool]);
  useEffect(() => { stage.current.theme(Object.fromEntries(now.current.map((o) => [o.id, o.colors]))); }, [dark]);
  useEffect(() => {
    if (!selected) return;
    commit(now.current.map((o) => (o.id === selected ? { ...o, open: true } : o)));
    document.querySelector(`[data-object="${selected}"]`)?.scrollIntoView({ block: "nearest" });
  }, [selected, commit]);

  // ---- saving and exporting --------------------------------------------------
  const isSpace = opened.space || objects.length !== 1 || isTurned(objects[0]) || objects[0].slug !== opened.slug;
  const only = isSpace ? null : objects[0];
  const dirty = only
    ? !same(only.values, only.defaults) || !same(only.colors, only.savedColors)
    : objects.length > 0 && JSON.stringify(objects.map(payload)) !== saved;
  const ready = objects.length > 0 && objects.every((o) => !o.busy && !o.problems);

  async function save(name = opened.name) {
    setSaving(true);
    try {
      if (only) {
        const data = await (await post(`/api/m/${only.slug}/save`, { values: only.values, colors: only.colors })).json();
        patch(only.id, { version: data.version, defaults: only.values, savedColors: only.colors });
        setOpened((o) => ({ ...o, version: data.version }));
      } else {
        const list = objects.map(payload);
        const data = await (await post("/api/space/save", { name, objects: list, replacing: opened.space ? opened.slug : "" })).json();
        setSaved(JSON.stringify(list));
        setOpened({ slug: data.slug, name, space: true, version: data.version });
        document.title = `${name} – PrintForge`;
        window.history.replaceState(null, "", pageUrl(`/m/${data.slug}`));
      }
      toast("Saved. The print files are up to date too.");
    } finally {
      setSaving(false);
    }
  }
  const onSave = () => (isSpace && !(opened.space && opened.slug) ? setNaming(true) : save().catch((e) => toast(e.message)));

  async function download(format) {
    const name = only ? only.slug : opened.space && opened.slug ? opened.slug : "space";
    let url;
    if (only) {
      const q = (v) => encodeURIComponent(JSON.stringify(v));
      url = `/api/m/${only.slug}/download?format=${format}&values=${q(only.values)}&colors=${q(only.colors)}&item=${encodeURIComponent(only.item)}&t=${encodeURIComponent(token)}`;
    } else {
      toast("Putting it together in OpenSCAD…", { stay: true });
      try {
        const res = await post("/api/space/export", { name: opened.name, format, objects: objects.map(payload) });
        url = URL.createObjectURL(await res.blob());
        toast(res.headers.get("X-PrintForge-Note") || `Exported ${objects.length} prints as one .${format} file.`);
      } catch (error) {
        return toast(error.message);
      }
    }
    const a = document.createElement("a");
    a.href = url;
    a.download = only ? "" : `${name}.${format}`;
    document.body.append(a);
    a.click();
    a.remove();
    if (!only) setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  useEffect(() => {
    if (!isSpace || !dirty) return;
    const warn = (event) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [isSpace, dirty]);

  // ---- the AI saved a new version ----------------------------------------------
  const openedRef = useRef(opened);
  openedRef.current = opened;
  useEffect(() => {
    let stop = false;
    (async () => {
      while (!stop) {
        await new Promise((r) => setTimeout(r, 2000));
        if (document.hidden) continue;
        const names = new Set(now.current.map((o) => o.slug));
        if (openedRef.current.space && openedRef.current.slug) names.add(openedRef.current.slug);
        for (const which of names) {
          try {
            const { version } = await (await api(`/api/m/${which}/version`)).json();
            const { slug: page, space, version: mine } = openedRef.current;
            if (space && which === page) {
              if (version && mine && version !== mine) window.location.reload();
              continue;
            }
            const old = now.current.filter((o) => o.slug === which && o.version !== version);
            if (!version || !old.length) continue;
            const meta = await load(which);
            for (const o of old) {
              const kept = openedRef.current.space || now.current.length > 1 ? pickKnown(changedValues(o, o.defaults), meta.values) : {};
              patch(o.id, { version: meta.version, parameters: meta.parameters, defaults: meta.values, values: { ...meta.values, ...kept }, savedColors: meta.colors });
              build(o.id);
            }
            toast(`Your AI updated “${meta.name}”.`);
          } catch {
            // a hiccup; try again next time
          }
        }
      }
    })();
    return () => { stop = true; };
  }, [build, load, patch, toast]);

  // ---- keys --------------------------------------------------------------------
  useEffect(() => {
    const press = (event) => {
      if (event.target.closest("input, textarea, [role=dialog], [role=listbox], [role=menu]")) return;
      const key = event.key.toLowerCase();
      const mod = event.metaKey || event.ctrlKey;
      if (mod && key === "z") stepBack();
      else if (mod && key === "d" && selected) duplicate(selected);
      else if (mod) return;
      else if ((key === "delete" || key === "backspace") && selected) remove(selected);
      else if (key === "escape") setSelected(null);
      else if (key === "m") setTool("translate");
      else if (key === "r") setTool("rotate");
      else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [duplicate, remove, selected, stepBack]);

  // ---- dropping prints and files ---------------------------------------------------
  const drop = async (event) => {
    event.preventDefault();
    setDropping(false);
    const spot = stage.current.spot(event.clientX, event.clientY);
    const which = event.dataTransfer.getData(DRAG_TYPE);
    if (which) return addHere(which, spot);
    for (const file of [...event.dataTransfer.files]) {
      toast(`Importing “${file.name}”…`, { stay: true });
      try {
        await addHere(await importFile(file), spot);
        toast("");
      } catch (error) {
        toast(error.message);
      }
    }
  };
  const over = (event) => {
    if (!event.dataTransfer.types.includes(DRAG_TYPE) && !isFileDrag(event)) return;
    event.preventDefault();
    setDropping(true);
  };

  const fallback = useMemo(() => cssVar("--model", "#8fb4ff").toUpperCase(), [dark]);
  const imported = only?.kind === "imported";
  const problems = objects.filter((o) => o.problems);
  return (
    <div id="app">
      <header id="topbar">
        <Button id="toggle-left" size="sm" variant="ghost" shape="square" icon={SidebarSimple} aria-label="Show or hide your prints" aria-pressed={left} onClick={() => setLeft(!left)} />
        <a className="brand" id="home-link" href={pageUrl("/")} title="All prints"><Logo /><span className="brand-name">PrintForge</span></a>
        <span className="slash" aria-hidden="true">/</span>
        <h1 id="model-name">{isSpace && !opened.space ? "New space" : opened.name}</h1>
        <div className="topbar-right">
          {dirty && ready && <Button id="save-btn" size="sm" variant="primary" loading={saving} onClick={onSave}>{isSpace ? "Save space" : "Save"}</Button>}
          <DropdownMenu>
            <DropdownMenu.Trigger render={<Button id="export-btn" size="sm" icon={DownloadSimple} disabled={!ready}>Export</Button>} />
            <DropdownMenu.Content align="end">
              {imported && <DropdownMenu.Item id="dl-original" onClick={() => download("original")}>Original file</DropdownMenu.Item>}
              <DropdownMenu.Item id="dl-3mf" onClick={() => download("3mf")}>3MF, with colors</DropdownMenu.Item>
              <DropdownMenu.Item id="dl-stl" onClick={() => download("stl")}>STL</DropdownMenu.Item>
              {!imported && <DropdownMenu.Item id="dl-scad" onClick={() => download("scad")}>OpenSCAD file</DropdownMenu.Item>}
            </DropdownMenu.Content>
          </DropdownMenu>
          <Button id="toggle-right" className="flip" size="sm" variant="ghost" shape="square" icon={SidebarSimple} aria-label="Show or hide settings" aria-pressed={right} onClick={() => setRight(!right)} />
        </div>
      </header>

      <div id="layout">
        {left && <Shelf onAdd={(which) => addHere(which, "beside")} toast={toast} />}

        <main id="viewer" ref={pane} className={dropping ? "dropping" : ""} onDragOver={over} onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget) && setDropping(false)} onDrop={drop}>
          <div className="overlay top">
            {selected && (
              <div className="views" role="group" aria-label="Tool">
                <button type="button" id="tool-move" aria-pressed={tool === "translate"} title="Move (M)" onClick={() => setTool("translate")}><ArrowsOutCardinal size={14} /> Move</button>
                <button type="button" id="tool-turn" aria-pressed={tool === "rotate"} title="Turn (R)" onClick={() => setTool("rotate")}><ArrowsClockwise size={14} /> Turn</button>
              </div>
            )}
            <div className="views" role="group" aria-label="View">
              {[["iso", "3D"], ["front", "Front"], ["side", "Side"], ["top", "Top"]].map(([key, label]) => (
                <button key={key} type="button" data-view={key} onClick={() => stage.current.view(key)}>{label}</button>
              ))}
            </div>
          </div>
          {!objects.length && !problem && !slug && <p className="hint">Drag a print here from the left, or drop a 3MF, STL or SCAD file.</p>}
          {problem && <p className="hint">{problem}</p>}
          <div className="overlay bottom">
            {size && <span id="model-size" className="chip mono">{sizeText(size, 1)}</span>}
            {objects.some((o) => o.busy) && <span id="building" className="chip">Building…</span>}
            <span className="tips">{selected ? "Drag to move · Arrows for height · Delete to remove" : "Click a print to move it · Drag to look around"}</span>
          </div>
          {problems.length > 0 && (
            <div id="errors" role="alert">
              {problems.map((o) => <div key={o.id}><strong>{o.name}</strong><ul>{o.problems.map((p) => <li key={p}>{p}</li>)}</ul></div>)}
            </div>
          )}
        </main>

        {right && (
          <aside id="panel" aria-label="Settings">
            {objects.map((o) => (
              <Collapsible.Root key={o.id} open={o.open} onOpenChange={(open) => patch(o.id, { open })} className={`card object ${o.id === selected ? "selected" : ""}`} data-object={o.id} data-slug={o.slug}>
                <div className="object-head">
                  <Collapsible.Trigger render={<button type="button" className="object-name" />}>
                    <CaretRight size={12} weight="bold" className="caret" />
                    <span>{o.name}</span>
                  </Collapsible.Trigger>
                  <Button size="sm" variant="ghost" shape="square" icon={Copy} aria-label={`Duplicate ${o.name}`} title="Duplicate" onClick={() => duplicate(o.id)} />
                  <Button size="sm" variant="ghost" shape="square" icon={Trash} aria-label={`Remove ${o.name} from the space`} title="Remove from the space" onClick={() => remove(o.id)} />
                </div>
                <Collapsible.Panel className="object-body">
                  {o.items.length > 0 && (
                    <div className="row item-row">
                      <span className="row-label">Show</span>
                      <Select
                        size="sm" aria-label="Object to show" value={o.item || "*"}
                        items={{ "*": `Everything (${o.items.length} objects)`, ...Object.fromEntries(o.items.map((n) => [n, n])) }}
                        onValueChange={(v) => { remember(); patch(o.id, { item: v === "*" ? "" : v, target: { ...centre(o.id), z: 0 } }); build(o.id); }}
                      />
                    </div>
                  )}
                  <Settings
                    object={o} fallback={fallback}
                    onValues={(values) => { patch(o.id, { values }); later(o.id); }}
                    onColors={(colors) => { patch(o.id, { colors }); stage.current.paint(o.id, colors); }}
                  />
                  <Position object={o} onPlace={(change) => move(o.id, { ...pick(o, PLACE), ...change })} onTurn={(turn) => move(o.id, stage.current.turned(o.id, pick(o, PLACE), turn))} onBed={() => move(o.id, { ...pick(o, PLACE), z: Math.round((o.z - stage.current.bounds(o.id).min.z) * 1000) / 1000 })} />
                  {(!same(o.values, o.defaults) || !same(o.colors, o.savedColors)) && (
                    <Button size="sm" variant="ghost" className="reset" onClick={() => { remember(); patch(o.id, { values: o.defaults, colors: o.savedColors }); build(o.id); }}>Reset settings</Button>
                  )}
                </Collapsible.Panel>
              </Collapsible.Root>
            ))}
            <Ask objects={objects} name={isSpace && !opened.space ? "" : opened.name} isSpace={isSpace} />
          </aside>
        )}
      </div>

      {naming && <NameSpace onClose={() => setNaming(false)} save={save} />}
      {toastNode}
      <datalist id="filaments">
        {["#FFFFFF", "#000000", "#8E9089", "#C12E1F", "#F2B822", "#F4EE2A", "#FF6A13", "#00AE42", "#0A2989", "#0086D6", "#5E43B7", "#F5547C", "#9D432C", "#F7E6DE"].map((c) => <option key={c} value={c} />)}
      </datalist>
    </div>
  );

  function centre(id) {
    const box = stage.current.bounds(id);
    return { x: (box.min.x + box.max.x) / 2, y: (box.min.y + box.max.y) / 2 };
  }
}

const pickKnown = (values = {}, known) => Object.fromEntries(Object.entries(values).filter(([k]) => k in known));

function colorsOf(full, item) {
  return [...new Set(full.parts.filter((p) => !item || p.item === item).map((p) => p.color || ""))];
}

function Position({ object, onPlace, onTurn, onBed }) {
  const [open, setOpen] = useState(false);
  return (
    <Collapsible.Root open={open} onOpenChange={setOpen} className="position">
      <Collapsible.Trigger render={<button type="button" className="position-name" />}>
        <CaretRight size={10} weight="bold" className="caret" /> Position
      </Collapsible.Trigger>
      <Collapsible.Panel>
        {[["Move (mm)", ["x", "y", "z"], onPlace], ["Turn (°)", ["rx", "ry", "rz"], onTurn]].map(([label, keys, change]) => (
          <div className="row" key={label}>
            <span className="row-label">{label}</span>
            <div className="triple">
              {keys.map((k) => (
                <label key={k}><span>{k.at(-1).toUpperCase()}</span><Draft type="number" step={k.length > 1 ? 5 : 1} aria-label={`${label} ${k.at(-1).toUpperCase()}`} value={object[k]} read={readNumber} onValue={(v) => change({ [k]: v })} /></label>
              ))}
            </div>
          </div>
        ))}
        <Button size="sm" className="on-bed" onClick={onBed}>Put on the bed</Button>
      </Collapsible.Panel>
    </Collapsible.Root>
  );
}

function NameSpace({ onClose, save }) {
  const [name, setName] = useState("");
  return (
    <FormDialog title="Save this space" ok="Save" onClose={onClose} submit={() => { if (!name.trim()) throw new Error("Give it a name."); return save(name.trim()); }}>
      <Input id="dialog-name" aria-label="Name" placeholder="Desk set" maxLength={60} autoFocus autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />
    </FormDialog>
  );
}

// The message the user pastes into their chat. It carries everything the AI
// needs (their note and all they changed), so the AI can act on it at once.
function message(objects, name, isSpace, note) {
  const lines = [`PrintForge - changes for ${name ? `"${name}"` : "a new space (not saved yet)"}:`, note.trim() || "(No note - just apply my settings.)", ""];
  if (isSpace) lines.push("Prints in this space (mm and degrees, as in OpenSCAD's translate and rotate):");
  for (const o of objects) {
    const labels = Object.fromEntries(o.parameters.map((p) => [p.name, p.label || p.name]));
    const changed = Object.entries(changedValues(o, o.defaults));
    const colors = Object.entries(o.colors);
    if (isSpace) lines.push(`"${o.name}"${o.item ? ` (only ${o.item})` : ""}: position [${o.x}, ${o.y}, ${o.z}]${isTurned(o) ? `, rotation [${o.rx}, ${o.ry}, ${o.rz}]` : ""}`);
    if (changed.length) lines.push("Slider settings I changed:", ...changed.map(([k, v]) => `- ${labels[k]} (${k}): ${show(v)}`));
    else if (!isSpace) lines.push("Slider settings: unchanged.");
    if (colors.length) lines.push("Colors I picked:", ...colors.map(([from, to]) => `- ${from || "the plain color"} is now ${to}`));
  }
  return lines.join("\n");
}

function Ask({ objects, name, isSpace }) {
  const [note, setNote] = useState("");
  const [status, setStatus] = useState(null);
  const copy = async () => {
    const text = message(objects, name, isSpace, note);
    const paste = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘V" : "Ctrl+V";
    try {
      await navigator.clipboard.writeText(text);
      setStatus({ text: `Copied. Now paste it into your chat (${paste}) and press Enter.` });
    } catch {
      setStatus({ text: "Couldn't copy by itself. Copy the text below and paste it into your chat.", message: text });
    }
  };
  return (
    <section className="card ask">
      <h2>Ask for changes</h2>
      <p className="muted">Write what to change, copy it, and paste it into your chat. Your settings come along.</p>
      <InputArea id="feedback-note" aria-label="What to change" rows={3} placeholder="e.g. Make it 10 mm taller and remove the holes" value={note} onChange={(e) => setNote(e.target.value)} />
      <Button id="feedback-btn" variant="primary" disabled={!objects.length} onClick={copy}>Copy for AI</Button>
      {status && <p id="feedback-status" role="status" className="muted">{status.text}</p>}
      {status?.message && <InputArea aria-label="Message to copy" readOnly rows={6} value={status.message} onFocus={(e) => e.target.select()} />}
    </section>
  );
}
