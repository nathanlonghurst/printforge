// One print's sliders, text boxes and colors.
import { useEffect, useState } from "react";
import { Input } from "@cloudflare/kumo/components/input";
import { Select } from "@cloudflare/kumo/components/select";
import { Slider } from "@cloudflare/kumo/components/slider";
import { Switch } from "@cloudflare/kumo/components/switch";

// A text box that keeps what is being typed, and reports it once it makes sense.
export function Draft({ value, read, onValue, ...rest }) {
  const [text, setText] = useState(null); // null = not being edited
  return (
    <Input
      {...rest}
      size="sm"
      value={text ?? String(value ?? "")}
      onChange={(e) => {
        setText(e.target.value);
        const next = read(e.target.value);
        if (next !== undefined) onValue(next);
      }}
      onBlur={() => setText(null)}
    />
  );
}

export const readNumber = (text) => (text.trim() === "" || Number.isNaN(Number(text)) ? undefined : Number(text));
const readHex = (text) => {
  const hex = text.startsWith("#") ? text : `#${text}`;
  return /^#[0-9a-f]{6}$/i.test(hex) ? hex.toUpperCase() : undefined;
};
const readVector = (text) => {
  const parts = text.split(",").map(readNumber);
  return parts.includes(undefined) ? undefined : parts;
};

export function ColorRow({ label, value, onValue }) {
  return (
    <div className="row color-row">
      <label>
        <span>{label}</span>
        <input type="color" list="filaments" value={value.toLowerCase()} onChange={(e) => onValue(e.target.value.toUpperCase())} />
      </label>
      <Draft className="mono" maxLength={7} spellCheck={false} aria-label={`${label} hex code`} value={value.toUpperCase()} read={readHex} onValue={onValue} />
    </div>
  );
}

function Row({ param, value, onValue }) {
  const label = param.label || param.name;
  if (param.kind === "color") return <ColorRow label={label} value={String(value)} onValue={onValue} />;
  if (param.kind === "bool") {
    return <div className="row"><Switch label={label} controlFirst={false} size="sm" checked={Boolean(value)} onCheckedChange={onValue} /></div>;
  }
  if (param.kind === "slider") {
    return (
      <div className="row">
        <span className="row-label">{label}</span>
        <div className="slider-row">
          <Slider size="sm" getAriaLabel={() => label} min={param.min} max={param.max} step={param.step || 1} value={value} onValueChange={onValue} />
          <Draft type="number" min={param.min} max={param.max} step={param.step || 1} aria-label={`${label} value`} value={value} read={readNumber} onValue={onValue} />
        </div>
      </div>
    );
  }
  let field;
  if (param.kind === "choice") {
    const items = Object.fromEntries(param.options.map((o) => [String(o.value), o.label]));
    field = <Select size="sm" aria-label={label} items={items} value={String(value)} onValueChange={(v) => v !== null && onValue(param.options.find((o) => String(o.value) === v).value)} />;
  } else if (param.kind === "number") {
    field = <Draft type="number" aria-label={label} value={value} read={readNumber} onValue={onValue} />;
  } else if (param.kind === "vector") {
    field = <Draft aria-label={label} value={value.join(", ")} read={readVector} onValue={onValue} />;
  } else {
    field = <Input size="sm" aria-label={label} maxLength={param.max_length} value={value ?? ""} onChange={(e) => onValue(e.target.value)} />;
  }
  return <div className="row"><span className="row-label">{label}</span>{field}</div>;
}

export function Settings({ object, fallback, onValues, onColors }) {
  const groups = Map.groupBy(object.parameters, (p) => p.group || "Parameters");
  // Colors that no color parameter controls get a picker of their own.
  const fromParams = new Set(object.parameters.filter((p) => p.kind === "color").map((p) => String(object.values[p.name]).toUpperCase()));
  const own = (object.fileColors || []).filter((c) => !fromParams.has(c));
  return (
    <>
      <div className="params">
        {[...groups].map(([name, params]) => (
          <section key={name}>
            {(groups.size > 1 || name !== "Parameters") && <h3>{name}</h3>}
            {params.map((p) => (
              <Row key={p.name} param={p} value={object.values[p.name]} onValue={(v) => onValues({ ...object.values, [p.name]: v })} />
            ))}
          </section>
        ))}
      </div>
      {own.length > 0 && (
        <section className="colors">
          <h3>Colors</h3>
          {own.map((color, i) => (
            <ColorRow
              key={color}
              label={own.length === 1 ? "Color" : `Color ${i + 1}`}
              value={object.colors[color] || color || fallback}
              onValue={(hex) => {
                const next = { ...object.colors, [color]: hex };
                if (hex === color) delete next[color];
                onColors(next);
              }}
            />
          ))}
        </section>
      )}
    </>
  );
}

export function useDark() {
  const query = window.matchMedia("(prefers-color-scheme: dark)");
  const [dark, setDark] = useState(query.matches);
  useEffect(() => {
    const change = () => setDark(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, []);
  return dark;
}
