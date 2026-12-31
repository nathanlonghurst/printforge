import "@cloudflare/kumo/styles/standalone";
import "./ui.css";
import { createRoot } from "react-dom/client";
import { Editor } from "./Editor.jsx";
import { Library } from "./Library.jsx";
import { useDark } from "./Settings.jsx";

function Page() {
  document.documentElement.dataset.mode = useDark() ? "dark" : "light";
  const [first, slug] = window.location.pathname.split("/").filter(Boolean);
  return first ? <Editor slug={first === "m" ? slug || "" : ""} /> : <Library />;
}

createRoot(document.getElementById("root")).render(<Page />);
