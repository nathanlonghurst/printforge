export const token = new URLSearchParams(window.location.search).get("t") || "";

export function api(path, options = {}) {
  return fetch(path, { ...options, headers: { "X-PrintForge-Token": token, ...(options.headers || {}) } });
}

export const pageUrl = (path, extra = "") => `${path}?t=${encodeURIComponent(token)}${extra}`;

// POST JSON. Throws an Error whose message can be shown; .problems lists build errors.
export async function post(path, body) {
  let res;
  try {
    res = await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new Error("PrintForge is not running.");
  }
  if (res.ok) return res;
  const data = await res.json().catch(() => ({}));
  const error = new Error(data.error || data.problems?.[0] || `Server error (${res.status}).`);
  error.problems = data.problems || [error.message];
  throw error;
}

export const folderCall = async (action, body) => (await (await post(`/api/folders/${action}`, body)).json()).folder;
export const spaceCall = async (action, body) => (await post(`/api/space/${action}`, body)).json();

export async function importFile(file, folder = "") {
  const res = await api(`/api/import?name=${encodeURIComponent(file.name)}&folder=${encodeURIComponent(folder)}`, { method: "POST", body: file })
    .catch(() => { throw new Error(`${file.name}: PrintForge could not read it.`); });
  const data = await res.json();
  if (!res.ok) throw new Error(`${file.name}: ${data.error}`);
  return data.slug;
}

export const DRAG_TYPE = "application/x-printforge";
export const isFileDrag = (event) => event.dataTransfer?.types.includes("Files");
export const sizeText = (size, digits = 0) =>
  size ? `${[size.x, size.y, size.z].map((n) => Math.round(n * 10 ** digits) / 10 ** digits || (digits ? 0 : 1)).join(" × ")} mm` : "";
