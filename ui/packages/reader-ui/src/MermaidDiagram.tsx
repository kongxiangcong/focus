import { useEffect, useState, type ReactNode } from "react";
import type { MermaidConfig } from "mermaid";
import "./mermaid-diagram.css";

type Diagram = { url: string; width: number; label: string };

// Mermaid's configuration is shared. Apply each palette together with its render.
let queue = Promise.resolve();
let nextId = 0;

function palette(): MermaidConfig {
  const styles = getComputedStyle(document.documentElement);
  const color = (name: string) => styles.getPropertyValue("--reader-" + name).trim();
  return {
    startOnLoad: false, securityLevel: "strict", suppressErrorRendering: true,
    theme: "base", htmlLabels: false, flowchart: { htmlLabels: false },
    themeVariables: {
      darkMode: document.documentElement.dataset.theme === "dark",
      fontFamily: "system-ui, sans-serif", primaryColor: color("surface-1"),
      primaryTextColor: color("ink"), primaryBorderColor: color("accent"),
      lineColor: color("ink-2"), clusterBkg: color("paper"),
      clusterBorder: color("ink-3"), edgeLabelBackground: color("paper"),
    },
  };
}

export function MermaidDiagram({ source, children }: { source: string; children: ReactNode }) {
  const [diagram, setDiagram] = useState<Diagram>();
  const [failed, setFailed] = useState(false);
  const [fullSize, setFullSize] = useState(false);
  useEffect(() => {
    let revision = 0;
    function render() {
      const current = ++revision;
      queue = queue.then(async () => {
        if (revision !== current) return;
        const { default: mermaid } = await import("mermaid");
        if (revision !== current) return;
        mermaid.initialize(palette());
        const { svg } = await mermaid.render("focus-mermaid-" + ++nextId, source);
        if (revision !== current) return;
        const root = new DOMParser().parseFromString(svg, "image/svg+xml").documentElement;
        const width = Number(root.getAttribute("viewBox")?.split(/\s+/)[2]);
        if (root.localName !== "svg" || !(width > 0)) throw new Error("Invalid diagram");
        setDiagram({ url: "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg),
          width, label: root.querySelector("title")?.textContent || "Mermaid 图表" });
        setFailed(false);
      }).catch(() => {
        if (revision === current) { setDiagram(undefined); setFailed(true); }
      });
    }
    setFailed(false);
    setDiagram(undefined);
    render();
    const observer = new MutationObserver(render);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-accent"] });
    return () => { revision++; observer.disconnect(); };
  }, [source]);

  return <div className="reader-mermaid">
    {diagram && <div className="reader-mermaid__viewport" data-full-size={fullSize} tabIndex={0} role="region" aria-label={diagram.label} data-anno-ui="">
      <img src={diagram.url} alt={diagram.label} style={{ width: diagram.width }} />
    </div>}
    {diagram && <button className="reader-mermaid__size" type="button" data-anno-ui=""
      aria-pressed={fullSize} onClick={() => setFullSize(!fullSize)}>原始大小</button>}
    {diagram ? <details><summary data-anno-ui="">查看图表源码</summary>{children}</details> :
      <>{failed && <small data-anno-ui="" role="status">图表未能渲染，以下是原始源码。</small>}{children}</>}
  </div>;
}
