import "@cloudflare/kumo/styles/standalone";
import "./ui.css";
import { createRoot } from "react-dom/client";
import { Toasty } from "@cloudflare/kumo/components/toast";
import { TooltipProvider } from "@cloudflare/kumo/components/tooltip";
import { Editor } from "./Editor.jsx";
import { Home } from "./Home.jsx";
import { useDark } from "./Settings.jsx";

function Page() {
  document.documentElement.dataset.mode = useDark() ? "dark" : "light";
  const [first, slug] = window.location.pathname.split("/").filter(Boolean);
  return <Toasty><TooltipProvider>{first === "m" ? <Editor slug={slug} /> : <Home />}</TooltipProvider></Toasty>;
}

createRoot(document.getElementById("root")).render(<Page />);
