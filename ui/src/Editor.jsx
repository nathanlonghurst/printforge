// One object by itself, or a space: several objects placed together.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge } from "@cloudflare/kumo/components/badge";
import { Banner } from "@cloudflare/kumo/components/banner";
import { Breadcrumbs } from "@cloudflare/kumo/components/breadcrumbs";
import { Button } from "@cloudflare/kumo/components/button";
import { Collapsible } from "@cloudflare/kumo/components/collapsible";
import { DropdownMenu } from "@cloudflare/kumo/components/dropdown";
import { Empty } from "@cloudflare/kumo/components/empty";
import { LayerCard } from "@cloudflare/kumo/components/layer-card";
import { Select } from "@cloudflare/kumo/components/select";
import { Sidebar } from "@cloudflare/kumo/components/sidebar";
import { Tabs } from "@cloudflare/kumo/components/tabs";
import { Toolbar } from "@cloudflare/kumo/components/toolbar";
import { ArrowsClockwise } from "@phosphor-icons/react/dist/csr/ArrowsClockwise";
import { ArrowsOutCardinal } from "@phosphor-icons/react/dist/csr/ArrowsOutCardinal";
import { CaretRight } from "@phosphor-icons/react/dist/csr/CaretRight";
import { DownloadSimple } from "@phosphor-icons/react/dist/csr/DownloadSimple";
import { Eye } from "@phosphor-icons/react/dist/csr/Eye";
import { EyeSlash } from "@phosphor-icons/react/dist/csr/EyeSlash";
import { PencilSimple } from "@phosphor-icons/react/dist/csr/PencilSimple";
import { SidebarSimple } from "@phosphor-icons/react/dist/csr/SidebarSimple";
import { Trash } from "@phosphor-icons/react/dist/csr/Trash";
import { AddPanel } from "./AddPanel.jsx";
import { DRAG_TYPE, api, importFile, isFileDrag, pageUrl, post, sizeText, spaceCall, token } from "./api.js";
import { Back, IconButton, Logo, NameDialog, useToast } from "./bits.jsx";
import { cssVar, unpack } from "./mesh.js";
import { Draft, Settings, readNumber, useDark } from "./Settings.jsx";
import { Stage } from "./Stage.js";

const HOME = { x: 0, y: 0, z: 0, rx: 0, ry: 0, rz: 0 };
const PLACE = Object.keys(HOME);
const GAP = 10; // mm between prints added with the + button
const pick = (from, keys) => Object.fromEntries(keys.map((k) => [k, from[k]]));
const same = (a, b) => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort());
const payload = (o) => ({ slug: o.slug, values: changedValues(o, o.defaults), colors: o.colors, ...(o.item ? { item: o.item } : {}), ...pick(o, PLACE) });
const changedValues = (o, base) => Object.fromEntries(Object.entries(o.values).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(base[k])));
const CLIP = "printforge-copied";

export function Editor({ slug }) {
  const [objects, setObjects] = useState([]);
  const [selected, setSelected] = useState(null);
  const [tool, setTool] = useState("translate");
  const [opened, setOpened] = useState({ slug, name: "", space: false, version: null, folder: "" });
  const [adding, setAdding] = useState(false); // the left sidebar lists your objects
  const [saved, setSaved] = useState("[]"); // the space as last saved
  const savedRef = useRef(saved);
  savedRef.current = saved;
  const [saving, setSaving] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [size, setSize] = useState(null);
  const [problem, setProblem] = useState("");
  const [left, setLeft] = useState(window.innerWidth > 760);
  const [right, setRight] = useState(true);
  const [dropping, setDropping] = useState(false);
  const toast = useToast();
  const dark = useDark();

  const pane = useRef(null);
  const stage = useRef(null);
  const now = useRef([]); // the same objects, readable from anywhere without waiting for a redraw
  const undo = useRef([]);
  const timers = useRef({});
  const turns = useRef({}); // id -> number of the latest build
  const nextId = useRef(1);
  const byHand = useRef(null); // the objects before the drag in progress
  const queue = useRef(Promise.resolve()); // one thing is added at a time
  const openedRef = useRef(opened);
  const busy = useRef(false); // saving: the new version on disk is ours
  const open = useCallback((change) => {
    openedRef.current = { ...openedRef.current, ...change };
    setOpened(openedRef.current);
  }, []);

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
    let meta = await load(which);
    if (meta.space) { // a space inside a space: its prints join this one, in the same arrangement
      const ids = [];
      const shift = target === "beside" ? besideShift() : target;
      for (const one of meta.space) {
        ids.push(...(await add(one.slug, { target: null, from: { ...one, x: one.x + shift.x, y: one.y + shift.y, z: one.z + (shift.z || 0) }, quiet: true })));
      }
      return ids;
    }
    const { space, slug: page } = openedRef.current;
    if (space && !which.startsWith(`${page}.`)) { // a space keeps a copy of its own, so edits here never reach the original
      which = (await spaceCall("add", { space: page, slug: which })).slug;
      meta = await load(which);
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

  // Copies got names of their own, or the space was renamed.
  const reslug = useCallback((slugs, versions = {}) => {
    const change = (o) => (slugs[o.id] ? { ...o, slug: slugs[o.id], version: versions[o.id] ?? o.version } : o);
    undo.current = undo.current.map((list) => list.map(change));
    commit(now.current.map(change));
  }, [commit]);

  // Write the space to the library. Without `name`, over the one that is open.
  const store = useCallback(async (action, body) => {
    const sent = now.current;
    const list = sent.map(payload);
    busy.current = true;
    setSaving(true);
    try {
      const data = await spaceCall(action, { ...body, objects: list });
      const by = (values) => Object.fromEntries(sent.map((o, i) => [o.id, values[i]]));
      reslug(by(data.objects.map((o) => o.slug)), by(data.versions));
      setSaved(JSON.stringify(list.map((one, i) => ({ ...one, slug: data.objects[i].slug }))));
      open({ slug: data.slug, name: data.name, space: true, version: data.version });
      return data;
    } finally {
      busy.current = false;
      setSaving(false);
    }
  }, [open, reslug]);

  const visit = (to, name) => {
    document.title = `${name} – PrintForge`;
    window.history.replaceState(null, "", pageUrl(`/m/${to}`));
  };

  // Every way to add something goes through here. An object by itself stays as it
  // is: adding to it makes a new space, saved right away, with copies of both.
  const addHere = useCallback((which, target, from) => {
    queue.current = queue.current.then(async () => {
      try {
        const ids = await add(which, { target, from });
        if (from) { // pasted: beside everything, the way it was turned
          const taken = new Set(ids);
          const box = stage.current.bounds(ids[0]);
          const edge = Math.max(...now.current.filter((o) => !taken.has(o.id)).map((o) => stage.current.bounds(o.id).max.x));
          if (Number.isFinite(edge)) {
            const o = find(ids[0]);
            const spot = { ...pick(o, PLACE), x: Math.round(o.x + edge + GAP - box.min.x) };
            stage.current.place(o.id, spot);
            patch(o.id, spot);
            measure();
          }
        }
        if (!openedRef.current.space && now.current.length > 1) {
          const data = await store("new", { name: `${openedRef.current.name} space`, folder: openedRef.current.folder });
          visit(data.slug, data.name);
          undo.current = []; // the object alone is a page of its own
          toast(`Made a new space, “${data.name}”. The originals stay as they are.`);
        }
        setSelected(ids.length === 1 ? ids[0] : null);
        if (target === "beside" || from) stage.current.view();
      } catch (error) {
        toast(error.message);
      }
    });
    return queue.current;
  }, [add, measure, patch, store, toast]);

  const remove = useCallback((id) => {
    remember();
    commit(now.current.filter((o) => o.id !== id));
    stage.current.remove(id);
    setSelected((s) => (s === id ? null : s));
    measure();
  }, [commit, measure, remember]);

  const hide = useCallback((id, hidden) => {
    patch(id, { hidden });
    if (hidden) setSelected((s) => (s === id ? null : s));
  }, [patch]);

  const copy = useCallback((id) => {
    try { sessionStorage.setItem(CLIP, JSON.stringify(payload(find(id)))); } catch { /* private window */ }
  }, []);
  const paste = useCallback(() => {
    const one = JSON.parse(sessionStorage.getItem(CLIP) || "null");
    if (one) addHere(one.slug, null, one);
    return Boolean(one);
  }, [addHere]);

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
      try {
        const meta = await load(slug);
        document.title = `${meta.name} – PrintForge`;
        open({ slug, name: meta.name, space: Boolean(meta.space), version: meta.version, folder: meta.folder });
        if (meta.space) {
          for (const one of meta.space) await add(one.slug, { target: null, from: one, quiet: true });
          commit(now.current.map((o) => ({ ...o, open: false })));
          setSaved(JSON.stringify(now.current.map(payload)));
          setAdding(!now.current.length); // nothing else to do in an empty space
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
  useEffect(() => { stage.current.fixed = !opened.space; }, [opened.space, objects]);
  useEffect(() => { for (const o of objects) stage.current.hide(o.id, Boolean(o.hidden)); }, [objects]);
  useEffect(() => { stage.current.tool(tool); }, [tool]);
  useEffect(() => { stage.current.theme(Object.fromEntries(now.current.map((o) => [o.id, o.colors]))); }, [dark]);
  useEffect(() => {
    if (!selected) return;
    commit(now.current.map((o) => (o.id === selected ? { ...o, open: true } : o)));
    document.querySelector(`[data-object="${selected}"]`)?.scrollIntoView({ block: "nearest" });
  }, [selected, commit]);

  // ---- saving and exporting --------------------------------------------------
  const isSpace = opened.space;
  const only = isSpace ? null : objects[0];
  const dirty = only
    ? !same(only.values, only.defaults) || !same(only.colors, only.savedColors)
    : isSpace && JSON.stringify(objects.map(payload)) !== saved;
  const ready = objects.every((o) => !o.busy && !o.problems);

  async function save() {
    try {
      if (isSpace) await store("save", { name: opened.name, replacing: opened.slug });
      else {
        busy.current = true;
        setSaving(true);
        try {
          const data = await (await post(`/api/m/${only.slug}/save`, { values: only.values, colors: only.colors })).json();
          patch(only.id, { version: data.version, defaults: only.values, savedColors: only.colors });
          open({ version: data.version });
        } finally {
          busy.current = false;
          setSaving(false);
        }
      }
      toast("Saved. The print files are up to date too.");
    } catch (error) {
      toast(error.message);
    }
  }

  async function rename(name) {
    const data = await spaceCall("rename", { space: opened.slug, name });
    const swap = (which) => (which.startsWith(`${opened.slug}.`) ? data.slug + which.slice(opened.slug.length) : which);
    reslug(Object.fromEntries(now.current.map((o) => [o.id, swap(o.slug)])));
    setSaved((text) => JSON.stringify(JSON.parse(text).map((one) => ({ ...one, slug: swap(one.slug) }))));
    open({ slug: data.slug, name: data.name });
    visit(data.slug, data.name);
  }

  async function download(format) {
    const name = opened.slug;
    let url;
    if (only) {
      const q = (v) => encodeURIComponent(JSON.stringify(v));
      url = `/api/m/${only.slug}/download?format=${format}&values=${q(only.values)}&colors=${q(only.colors)}&item=${encodeURIComponent(only.item)}&t=${encodeURIComponent(token)}`;
    } else {
      toast("Putting it together in OpenSCAD…", { stay: true });
      try {
        const res = await post("/api/space/export", { name: opened.name, format, objects: objects.map(payload) });
        url = URL.createObjectURL(await res.blob());
        toast(res.headers.get("X-PrintForge-Note") || `Exported ${objects.length} ${objects.length === 1 ? "object" : "objects"} as one .${format} file.`);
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
  useEffect(() => {
    let stop = false;
    (async () => {
      while (!stop) {
        await new Promise((r) => setTimeout(r, 2000));
        if (document.hidden || busy.current) continue;
        const names = new Set(now.current.map((o) => o.slug));
        if (openedRef.current.space && openedRef.current.slug) names.add(openedRef.current.slug);
        for (const which of names) {
          try {
            const { version } = await (await api(`/api/m/${which}/version`)).json();
            if (busy.current) break;
            const { slug: page, space, version: mine } = openedRef.current;
            if (space && which === page) {
              if (!version || !mine || version === mine) continue;
              // The AI moved things, or only changed the shape of one object, which is picked up below.
              const meta = await load(which);
              const fresh = JSON.stringify(meta.space.map((o) => ({ slug: o.slug, values: o.values, colors: o.colors, ...(o.item ? { item: o.item } : {}), ...pick(o, PLACE) })));
              if (fresh === savedRef.current) open({ version: meta.version });
              else window.location.reload();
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
  }, [build, load, open, patch, toast]);

  // ---- keys --------------------------------------------------------------------
  useEffect(() => {
    const press = (event) => {
      if (event.target.closest("input, textarea, [role=dialog], [role=listbox], [role=menu]")) return;
      const key = event.key.toLowerCase();
      const mod = event.metaKey || event.ctrlKey;
      if (mod && key === "z") stepBack();
      else if (mod && key === "c" && !String(window.getSelection())) {
        const which = selected || (!openedRef.current.space && now.current[0]?.id);
        if (!which) return;
        copy(which);
      } else if (mod && key === "v") { if (!paste()) return; }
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
  }, [copy, paste, remove, selected, stepBack]);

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
  const home = pageUrl("/", opened.folder ? `&folder=${encodeURIComponent(opened.folder)}` : "");
  const problems = objects.filter((o) => o.problems);
  return (
    <div id="app">
      <header id="topbar">
        <Back onClick={() => { window.location.href = home; }} />
        <Logo />
        <nav id="crumbs" aria-label="Where you are">
          <Breadcrumbs size="sm">
            <Breadcrumbs.Link href={pageUrl("/")}>PrintForge</Breadcrumbs.Link>
            {opened.name && [
              <Breadcrumbs.Separator key="1" />,
              <Breadcrumbs.Link key="2" href={pageUrl("/", `&view=${isSpace ? "spaces" : "objects"}`)}>{isSpace ? "Spaces" : "Objects"}</Breadcrumbs.Link>,
              <Breadcrumbs.Separator key="3" />,
              <Breadcrumbs.Current key="4">{opened.name}</Breadcrumbs.Current>,
            ]}
          </Breadcrumbs>
          {isSpace && <IconButton id="rename" icon={PencilSimple} label="Rename" disabled={saving} onClick={() => setRenaming(true)} />}
        </nav>
        <div className="topbar-right">
          {dirty && ready && <Button id="save-btn" size="sm" variant="primary" loading={saving} onClick={save}>Save</Button>}
          <DropdownMenu>
            <DropdownMenu.Trigger render={<Button id="export-btn" size="sm" icon={DownloadSimple} disabled={!ready || !objects.length}>Export</Button>} />
            <DropdownMenu.Content align="end">
              {imported && <DropdownMenu.Item id="dl-original" onClick={() => download("original")}>Original file</DropdownMenu.Item>}
              <DropdownMenu.Item id="dl-3mf" onClick={() => download("3mf")}>3MF, with colors</DropdownMenu.Item>
              <DropdownMenu.Item id="dl-stl" onClick={() => download("stl")}>STL</DropdownMenu.Item>
              {!imported && <DropdownMenu.Item id="dl-scad" onClick={() => download("scad")}>OpenSCAD file</DropdownMenu.Item>}
            </DropdownMenu.Content>
          </DropdownMenu>
          <IconButton id="toggle-left" icon={SidebarSimple} label="Show or hide the left sidebar" aria-pressed={left} onClick={() => setLeft(!left)} />
          <IconButton id="toggle-right" className="flip" icon={SidebarSimple} label="Show or hide settings" aria-pressed={right} onClick={() => setRight(!right)} />
        </div>
      </header>

      <Sidebar.Provider contained open={left} collapsible="offcanvas" mobileBreakpoint={1} className="layout">
        <AddPanel open={adding} setOpen={setAdding} onAdd={(which) => addHere(which, "beside")} toast={toast} />

        <main id="viewer" ref={pane} className={dropping ? "dropping" : ""} onDragOver={over} onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget) && setDropping(false)} onDrop={drop}>
          <div className="overlay top">
            {selected && (
              <Tabs
                size="sm" value={tool} onValueChange={setTool} className="tools"
                tabs={[{ value: "translate", label: <><ArrowsOutCardinal size={14} /> Move</> }, { value: "rotate", label: <><ArrowsClockwise size={14} /> Turn</> }]}
              />
            )}
            <Toolbar size="sm" aria-label="View">
              {[["iso", "3D"], ["front", "Front"], ["side", "Side"], ["top", "Top"]].map(([key, label]) => (
                <Toolbar.Button key={key} data-view={key} onClick={() => stage.current.view(key)}>{label}</Toolbar.Button>
              ))}
            </Toolbar>
          </div>
          {isSpace && !objects.length && !problem && <div className="hint"><Empty title="This space is empty" description="Drag an object here from the left, or drop a 3MF, STL or SCAD file." /></div>}
          {problem && <div className="hint"><Empty title="Can't open this" description={problem} /></div>}
          <div className="overlay bottom">
            {size && <Badge variant="outline"><span id="model-size" className="mono">{sizeText(size, 1)}</span></Badge>}
            {objects.some((o) => o.busy) && <Badge variant="outline"><span id="building">Building…</span></Badge>}
            {isSpace && objects.length > 0 && <span className="tips">{selected ? "Drag to move · Arrows for height · Delete to remove" : "Click an object to move it · Drag to look around"}</span>}
          </div>
          {problems.length > 0 && (
            <div id="errors">
              {problems.map((o) => <Banner key={o.id} variant="error" title={o.name} description={<ul>{o.problems.map((p) => <li key={p}>{p}</li>)}</ul>} />)}
            </div>
          )}
        </main>

        {right && (
          <aside id="panel" aria-label="Settings">
            {objects.map((o) => (
              <Collapsible.Root key={o.id} open={o.open} onOpenChange={(now) => patch(o.id, { open: now })} render={<LayerCard />} className={`object ${o.id === selected ? "selected" : ""} ${o.hidden ? "hidden-object" : ""}`} data-object={o.id} data-slug={o.slug.split(".").pop()}>
                <div className="object-head">
                  <Collapsible.Trigger render={<Button size="sm" variant="ghost" className="fold object-name" />}>
                    <CaretRight size={12} weight="bold" className="caret" />
                    <span>{o.name}</span>
                  </Collapsible.Trigger>
                  {isSpace && objects.length > 1 && <IconButton className="hide-btn" icon={o.hidden ? EyeSlash : Eye} aria-pressed={Boolean(o.hidden)} tip={o.hidden ? "Show" : "Hide. It is still exported."} label={`${o.hidden ? "Show" : "Hide"} ${o.name}`} onClick={() => hide(o.id, !o.hidden)} />}
                  {isSpace && <IconButton icon={Trash} tip="Take it out of this space" label={`Remove ${o.name} from the space`} onClick={() => remove(o.id)} />}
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
                  {isSpace && <Position object={o} onPlace={(change) => move(o.id, { ...pick(o, PLACE), ...change })} onTurn={(turn) => move(o.id, stage.current.turned(o.id, pick(o, PLACE), turn))} onBed={() => move(o.id, { ...pick(o, PLACE), z: Math.round((o.z - stage.current.bounds(o.id).min.z) * 1000) / 1000 })} />}
                  {(!same(o.values, o.defaults) || !same(o.colors, o.savedColors)) && (
                    <Button size="sm" variant="ghost" className="reset" onClick={() => { remember(); patch(o.id, { values: o.defaults, colors: o.savedColors }); build(o.id); }}>Reset settings</Button>
                  )}
                </Collapsible.Panel>
              </Collapsible.Root>
            ))}
          </aside>
        )}
      </Sidebar.Provider>

      {renaming && <NameDialog title="Rename this space" ok="Rename" start={opened.name} onClose={() => setRenaming(false)} submit={rename} />}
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
      <Collapsible.Trigger render={<Button size="sm" variant="ghost" className="fold position-name" />}>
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
