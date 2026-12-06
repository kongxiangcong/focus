import React,{useEffect,useState} from "react";
import {createRoot} from "react-dom/client";
import {createPortal} from "react-dom";
import {z} from "zod";
import {createLibrary,defineComponent,Renderer} from "@openuidev/react-lang";
import {FocusReader} from "../../../reader-ui/src/FocusReader";
import {readerSuccess,type ReaderHost,type ReadingWindow} from "../../../reader-contracts/src";
import "../../../reader-ui/src/focus-tokens.css";
import "./editorial.css";

const s=z.string().min(1);
const Lead=defineComponent({name:"Lead",description:"Reading question",props:z.object({title:s,deck:s}),component:({props:p})=><header className="ed-lead"><h2>{p.title}</h2><p>{p.deck}</p></header>});
function Symbol({kind}:{kind:"dict"|"queue"|"boundary"}){return <svg width="40" height="34" viewBox="0 0 40 34" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">{kind==="dict"?<><rect x="4" y="4" width="30" height="24" rx="2"/><path d="M14 4v24M4 12h30M4 20h30"/></>:kind==="queue"?<><path d="M2 5h36M2 28h36"/>{[4,15,26].map(x=><rect key={x} x={x} y="10" width="8" height="13" rx="1"/>)}</>:<><path d="M20 1v32" strokeDasharray="3 3"/><path d="M2 17h33m-6-6 6 6-6 6"/></>}</svg>}
const Split=defineComponent({name:"Split",description:"Paired data stores",props:z.object({title:s,leftName:s,leftBody:s,rightName:s,rightBody:s}),component:({props:p})=><section className="ed-storage"><h3>{p.title}</h3><div className="ed-pair">{[[p.leftName,p.leftBody],[p.rightName,p.rightBody]].map(([name,body],i)=><div key={name}><Symbol kind={i?"queue":"dict"}/><strong>{name}</strong><p>{body}</p></div>)}</div></section>});
const Decision=defineComponent({name:"Decision",description:"Binary branch with terminal and continuing paths",props:z.object({title:s,actor:s,check:s,stopLabel:s,stopAction:s,goLabel:s,goAction:s}),component:({props:p})=><section className="ed-decision"><h3>{p.title}</h3><div className="ed-pivot"><small>{p.actor}</small><b>{p.check}</b></div><div className="ed-fork"><div><strong>⊣　{p.stopLabel}</strong><p>{p.stopAction}</p></div><div><strong>→　{p.goLabel}</strong><p>{p.goAction}</p></div></div></section>});
const Boundary=defineComponent({name:"Boundary",description:"Condition and consequence",props:z.object({title:s,body:s}),component:({props:p})=><aside className="ed-boundary"><Symbol kind="boundary"/><div><h3>{p.title}</h3><p>{p.body}</p></div></aside>});
const Transit=defineComponent({name:"Transit",description:"Round trip across a process boundary",props:z.object({title:s,forward:s,worker:s,result:s,finish:s}),component:({props:p})=><section className="ed-transit"><h3>{p.title}</h3><div className="ed-lanes"><div><strong>本地工作线程</strong><p>{p.finish}</p></div><div className="ed-routes"><span>{p.forward}<b>⟶</b></span><span>{p.result}<b>⟵</b></span></div><div><strong>工作进程</strong><p>{p.worker}</p></div></div></section>});
const components=[Lead,Split,Decision,Boundary,Transit];
const Page=defineComponent({name:"Page",description:"Ordered output",props:z.object({blocks:z.array(z.union([Lead.ref,Split.ref,Decision.ref,Boundary.ref,Transit.ref]))}),component:({props,renderNode})=><div className="ed-paper">{renderNode(props.blocks)}</div>});
const library=createLibrary({root:"Page",components:[Page,...components]});
const keys:Record<string,string[]>={Lead:["title","deck"],Split:["title","leftName","leftBody","rightName","rightBody"],Decision:["title","actor","check","stopLabel","stopAction","goLabel","goAction"],Boundary:["title","body"],Transit:["title","forward","worker","result","finish"]};
const data=JSON.parse(document.getElementById("model-output")!.textContent!);
const statements=data.blocks.map((b:Record<string,string>,i:number)=>{const fields=keys[b.type];if(!fields||!fields.every(k=>typeof b[k]==="string"))throw Error("Unexpected block");return "b"+i+" = "+b.type+"("+fields.map(k=>JSON.stringify(b[k])).join(",")+")"});
const response=["root = Page(["+statements.map((_:string,i:number)=>"b"+i).join(",")+"])",...statements].join("\n");
const source=Object.entries(data.source).map(([label,value])=>"**"+label+"**\n\n"+value).join("\n\n");
const view:ReadingWindow={status:"reading",source:{sourceId:"process-pool",title:"ProcessPoolExecutor",topicId:null},history:[],conversation:[],current:{sourceId:"process-pool",planId:"sample",chunkId:"pool",index:1,total:1,sectionPath:["ProcessPoolExecutor"],sourceMarkdown:source,sourceLines:[1,source.split("\n").length],images:[],translation:null,relevantGlossary:[],presentationStatus:"source-ready"}};
const snapshot=async()=>readerSuccess(view);
const host:ReaderHost={getReadingWindow:snapshot,continueReading:snapshot,sendMessage:snapshot};
function App(){const [slot,set]=useState<HTMLElement|null>(null);
useEffect(()=>{const observer=new MutationObserver(()=>{const footer=document.querySelector("article[data-chunk-key] > footer");if(!footer)return;const el=document.createElement("div");footer.before(el);observer.disconnect();set(el)});observer.observe(document.getElementById("root")!,{subtree:true,childList:true});return()=>observer.disconnect()},[]);
useEffect(()=>{if(slot){const timer=setTimeout(()=>slot.scrollIntoView({block:"start"}),300);return()=>clearTimeout(timer)}},[slot]);
return <><FocusReader host={host} appearance="mist"/>{slot&&createPortal(<details open className="ed-output"><summary>梳理这段</summary><Renderer library={library} response={response} isStreaming={false}/></details>,slot)}</>}
createRoot(document.getElementById("root")!).render(<App/>);
