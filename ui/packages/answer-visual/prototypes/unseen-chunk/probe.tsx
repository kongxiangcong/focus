import React, {useState} from "react";
import {createRoot} from "react-dom/client";
import {AnswerVisual} from "../../src/AnswerVisual";
import {ReadingChunk} from "../../../reader-ui/src/ReadingChunk";
import "../../../reader-ui/src/focus-tokens.css";
import "../../../reader-ui/src/reader-shell.css";
import "../../../reader-ui/src/mist-reader.css";
import type {ReaderChunk} from "../../../reader-contracts/src";

type Block = {type:"text";text:string} | {type:"flow"|"chart";id:string};
declare global {interface Window {publishBlocks:(blocks:Block[])=>void;sourceText:string;sampleTitle:string}}
const scope={sourceId:"graphlib",bundleVersion:"local",discussionId:"prototype",messageId:"chunk",answerRevision:"run"};
const chunk:ReaderChunk={sourceId:scope.sourceId,chunkId:"chunk",planId:"sample",index:1,total:1,sectionPath:[window.sampleTitle || "graphlib · TopologicalSorter"],sourceMarkdown:window.sourceText,sourceLines:[1,3],translation:null,images:[],relevantGlossary:[],presentationStatus:"source-ready"};
function App(){const [blocks,set]=useState<Block[]>([]);window.publishBlocks=set;return <div className="focus-reader focus-mist"><div className="focus-stream"><main className="focus-content"><ReadingChunk chunk={chunk} onReference={()=>{}} afterBody={<section id="explanation"><h3>梳理这段</h3>{blocks.map((b,i)=>b.type==="text"?<p key={i}>{b.text}</p>:<AnswerVisual key={i} scope={scope} visual={{schemaVersion:1,...scope,blocks:[b]}} language="zh"/> )}</section>}/></main></div></div>}
createRoot(document.getElementById("root")!).render(<App/>);
