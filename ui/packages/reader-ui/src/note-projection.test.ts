import { expect, it } from "vitest";
import type { ReaderChunk, SourceNote } from "@focus/reader-contracts";
import { projectSourceNotes } from "./note-projection";
import { chunkNoteMarks, segmentNoteMarks } from "./selected-source-note";

const chunk: ReaderChunk = { sourceId: "source", planId: "plan", chunkId: "one", index: 1, total: 2,
  bundleVersion: "v1", sourceLines: [1, 10], sourceMarkdown: "Text", sectionPath: [], translation: null, images: [], relevantGlossary: [], presentationStatus: "source-ready" as const };
const note: SourceNote = { noteId: "n1", sourceId: "source", revision: 1, bundle: "v1", content: "A note",
  kind: "thought", origin: "user", evidenceRole: "explanation", anchor: { sourceId: "source", bundle: "v1", sourceLines: [8, 16] },
  referenceStatus: "current", sourceUpdated: false, deleted: false, canUndo: false };
const groups = [{ id: "first", chunk }, { id: "second", chunk: { ...chunk, chunkId: "two", index: 2, sourceLines: [11, 20] as const } }];

it("projects a note once to the most overlapping paragraph, breaking ties by index", () => {
  expect([...projectSourceNotes([note], groups)]).toEqual([["second", [note]]]);
  const tied = { ...note, anchor: { ...note.anchor!, sourceLines: [8, 13] as const } };
  expect([...projectSourceNotes([tied], [...groups].reverse())]).toEqual([["first", [tied]]]);
});

it("leaves unanchored, old, unloaded, foreign and permanently deleted notes in materials only", () => {
  const notes: SourceNote[] = [
    { ...note, anchor: null }, { ...note, sourceUpdated: true },
    { ...note, anchor: { ...note.anchor!, bundle: "old" } },
    { ...note, anchor: { ...note.anchor!, sourceLines: [50, 60] } },
    { ...note, sourceId: "other" }, { ...note, anchor: { ...note.anchor!, sourceId: "other" } },
    { ...note, deleted: true },
  ];
  expect(projectSourceNotes(notes, groups).size).toBe(0);
  expect(projectSourceNotes([note], [{ id: "unknown", chunk: { ...chunk, bundleVersion: undefined } }]).size).toBe(0);
});

it("keeps undoable notes and uses only the latest occurrence of a revisited paragraph", () => {
  const deleted = { ...note, deleted: true, canUndo: true };
  expect([...projectSourceNotes([deleted], [...groups, { ...groups[1], id: "revisit" }])]).toEqual([["revisit", [deleted]]]);
});

it("projects discussion placement as small-chunk notes while excluding sentence notes", () => {
  const placed: SourceNote = { ...note, anchor: null, placement: note.anchor! };
  expect([...projectSourceNotes([placed], groups)]).toEqual([["second", [placed]]]);
  const sentence: SourceNote = { ...note, sentence: { planId: "plan", chunkId: "one", layer: "source", range: { start: 0, end: 4 }, quote: { exact: "Text", prefix: "", suffix: "" } } };
  expect(projectSourceNotes([sentence], groups).size).toBe(0);
});

it("projects selected notes by stable Segment and relocates the exact quote after a repair and replan", () => {
  const selected: SourceNote = { ...note, selection: { layer: "translation", planId: "plan", bundleVersion: "v1",
    readingVersion: 1, chunkIds: ["one"], ranges: [{ segmentId: "md-10-25", start: 2, end: 5, quote: "😀原句" }],
    chunkRanges: [{ chunkId: "one", ranges: [{ start: 2, end: 5 }] }] } };
  const revised = { id: "md-10-25", text: "更正前缀**😀原句**。" };
  const rebuilt = { ...chunk, planId: "new", chunkId: "three", translation: `标题\n\n${revised.text}`,
    translationProjection: { readingVersion: 1, segments: [{ id: revised.id, start: 4, end: 16 }] } };
  const otherVersion = { ...rebuilt, translationProjection: { ...rebuilt.translationProjection, readingVersion: 2 } };
  expect([...projectSourceNotes([selected], [{ id: "new", chunk: rebuilt }, { id: "other", chunk: otherVersion }])])
    .toEqual([["new", [selected]]]);
  expect(chunkNoteMarks(rebuilt, "translation", [selected])).toMatchObject([{ start: 7, end: 11 }]);
  expect(segmentNoteMarks(revised, [selected])).toMatchObject([{ start: 4, end: 8 }]);
  const ambiguous = { ...revised, text: "新句 **😀原句** 与 **😀原句**。" };
  expect(segmentNoteMarks(ambiguous, [selected])).toEqual([]);
});

it("keeps bounded historical offsets for unchanged wording and falls back to the note list after an edit", () => {
  const segment = { id: "md-10-25", text: "甲😀原句乙" };
  const range = { segmentId: segment.id, start: 1, end: 4 };
  const selected: SourceNote = { ...note, selection: { layer: "translation", planId: "plan", bundleVersion: "v1",
    readingVersion: 1, chunkIds: ["one"], ranges: [range], chunkRanges: [] } };
  const rebuilt = { ...chunk, planId: "new", translation: `标题\n\n${segment.text}`,
    translationProjection: { readingVersion: 1, segments: [{ id: segment.id, start: 4, end: 9 }] } };
  expect(segmentNoteMarks(segment, [selected])).toMatchObject([{ start: 1, end: 5 }]);
  expect(chunkNoteMarks(rebuilt, "translation", [selected])).toMatchObject([{ start: 4, end: 8 }]);
  const edited = { ...segment, text: "另一句译文。", revised: true };
  const editedChunk = { ...rebuilt, translation: edited.text,
    translationProjection: { readingVersion: 1, segments: [{ id: edited.id, start: 0, end: 6, revised: true }] } };
  expect(segmentNoteMarks(edited, [selected])).toEqual([]);
  expect(chunkNoteMarks(editedChunk, "translation", [selected])).toEqual([]);
  expect([...projectSourceNotes([selected], [{ id: "new", chunk: editedChunk }])]).toEqual([["new", [selected]]]);
});
