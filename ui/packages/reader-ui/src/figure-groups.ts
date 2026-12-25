import { createContext, useMemo } from "react";
import type { ReadingWindow } from "@focus/reader-contracts";
import { imageIdentity, imageUrl, type Figure } from "./figures";

export type FigureGroups = { version?: string | null; byImage: ReadonlyMap<string, Figure>; zoom?: (figure: Figure, origin: HTMLElement) => void };
export const FigureGroupContext = createContext<FigureGroups>({ byImage: new Map() });

export function useFigureGroups(view?: ReadingWindow | null) {
  const sourceId = view?.source.sourceId ?? "";
  const version = view?.sourceBundleVersion;
  const groups = JSON.stringify(view?.figureGroups ?? []);
  return useMemo(() => {
    const byImage = new Map<string, Figure>();
    if (version) for (const group of JSON.parse(groups) as NonNullable<ReadingWindow["figureGroups"]>) {
      const panels = group.members.map(name => imageUrl(name, sourceId) + "?bundle=" + version);
      const figure = { id: imageIdentity(panels[0], sourceId), sourceId, label: "图 " + group.number,
        caption: group.caption, src: group.preview, full: group.full, panels };
      for (const [i, panel] of panels.entries()) {
        byImage.set(imageIdentity(panel, sourceId), figure);
        const archived = `/reader/historical-assets/${encodeURIComponent(sourceId)}/${version}/${group.members[i]}`;
        byImage.set(imageIdentity(archived, sourceId), figure);
      }
    }
    return { version, byImage };
  }, [groups, version, sourceId]);
}
