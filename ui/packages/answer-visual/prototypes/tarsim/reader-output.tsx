import React,{useEffect,useState} from "react";
import {createRoot} from "react-dom/client";
import {createPortal} from "react-dom";
import {createLibrary,defineComponent,Renderer} from "@openuidev/react-lang";
import {z} from "zod";
import {FocusReader} from "../../../reader-ui/src/FocusReader";
import {readerSuccess,type ReadingWindow,type ReaderHost} from "../../../reader-contracts/src";
import "../../../reader-ui/src/focus-tokens.css";
import {Architecture,Flow,Sequence,Overlap,Windows,Union} from "./diagrams";
import {titles,sources,messages,phases} from "./data";
import "./output.css";

const seq=["sequenceDiagram",...["C as CoreController","S as CSM","D as Shared DMA","E as Compute Engine","M as VMEM Calendar"].map(s=>"    participant "+s)];
const ids:Record<string,string>={CoreController:"C",CSM:"S","Shared DMA":"D","Compute Engine":"E","VMEM Calendar":"M"};
messages.forEach(([a,b,label],i)=>{seq.push("    "+ids[a]+([1,3,8,10].includes(i)?"-->>":"->>")+ids[b]+": "+label);if(i===5)seq.push("    Note over E,M: 当前模型预演并冻结大部分计算窗口")});
seq.push("    Note over C,S: 下一 SL 可按槽位、别名与策略提前推进");
const original=sources.map((rows,i)=>"### 3."+(i+1)+" "+titles[i]+"\n\n"+rows.map((p,j)=>{
 if(i===1&&j===0)return "```mermaid\n"+seq.join("\n")+"\n```";
 if(i===0&&j===1)return "同一拍内按以下固定阶段处理：\n\n| Phase | 优先级 | 主要工作 |\n|---|---|---|\n"+phases.map(([n,d],k)=>"|"+n+"|"+k+"|"+d+"|").join("\n");
 if(i===3&&j===0)return "`SimulationRun.cycles`（`cluster.py:158`）定义为：\n\n$$\nT=\\max(t_{\\mathrm{store\\_retired}})-\\min(t_{\\mathrm{entry\\_accepted}})\n$$";
 return p}).join("\n\n")).join("\n\n");
const view:ReadingWindow={status:"reading",source:{sourceId:"tarsim",title:"TarSim · 时序推进与执行生命周期",topicId:null},current:{sourceId:"tarsim",planId:"chapter-3",chunkId:"3",index:1,total:1,sectionPath:["3. 时序推进与执行生命周期"],sourceLines:[1,original.split("\n").length],sourceMarkdown:original,translation:null,images:[],relevantGlossary:[],presentationStatus:"source-ready"},history:[],conversation:[]};
const snapshot=async()=>readerSuccess(view);
const host:ReaderHost={getReadingWindow:snapshot,continueReading:snapshot,sendMessage:snapshot};
const figures={phase:Flow,sequence:Sequence,overlap:Overlap,architecture:Architecture,windows:Windows,union:Union};
const captions={
phase:["同拍交接","按优先级从左至右。零控制延迟模型允许四个阶段在同一拍内完成。"],
sequence:["一个 SL 的模块交互","沿生命线向下读。实线表示请求、发布或信号，虚线表示响应或完成通知；消息间距没有周期刻度。"],
overlap:["跨 SL 的两种执行约束","区间只表达先后或允许的交叠；长度与重叠比例均为示意。"],
architecture:["仿真执行架构","箭头表示约束与预测结果的传递。这是模拟器的职责分工图。"],
windows:["执行周期与归因窗口","共同起点，两个终点可重合。归因窗口右端开放；图中长度不表示实测周期。"],
union:["机制示意 · 非实测数据","假设窗口 [0,12)，Busy 为 [1,5) 与 [3,7)。并集 [1,7) 覆盖 6 拍，利用率为 6/12。"]};
const Block=defineComponent({name:"TechnicalFigure",description:"Render a typed static figure",props:z.object({kind:z.enum(["phase","sequence","overlap","architecture","windows","union"])}),component:({props})=>{const kind=props.kind,Draw=figures[kind];return <figure data-figure={kind}><figcaption>{captions[kind][0]}</figcaption><Draw/><p className="ts-caption">{captions[kind][1]}</p></figure>}});
const library=createLibrary({components:[Block],root:"TechnicalFigure"});
function Fig({kind}:{kind:keyof typeof figures}){return <Renderer library={library} response={'root = TechnicalFigure('+JSON.stringify(kind)+')'} isStreaming={false}/>}
function Output(){return <details className="ts-output" open><summary>梳理这段</summary><div className="ts-print"><h3>从一次任务交接，读到两个统计终点</h3><p>先看全局时钟怎样把资源交给下一项任务，再跟随一个 Sublayer 走到 Store 退休。读到统计公式时，区分任务结束和 Cluster 排空就有了具体依据。</p>
<h4>3.1　一个 Cycle 内发生了什么？</h4><p><code>_pending</code> 按 <code>(cycle, phase, sequence, callback)</code> 管理未来事件。处理当前拍后，时钟直接跳到下一个已登记时刻。</p><Fig kind="phase"/><p>实际 RTL 的寄存时序、DMA 状态机切换或 CSR 编程都可能拉长交接。重新预测 DMA 或 PARAM 时，<code>cancel()</code> 只能撤销尚未触发的事件。</p>
<h4>3.2　追踪一次 Sublayer，再看哪里可以重叠</h4><Fig kind="sequence"/><p>预取只前瞻一个 SL。Controller 先检查 VMEM 槽位与 DDR 别名；计算准入后，通常在 ISSUE 前预演，并冻结大部分计算窗口。图中是代表性顺序，具体触发点受状态、依赖和策略约束。</p><Fig kind="overlap"/><p>Compute 完成后仍要分别观察 Store 请求、传输、写响应和资源退休。全部任务和尾部资源完成后才记录 <code>cluster_drained</code>。</p>
<h4>3.3　局部预测如何接上全局事件钟？</h4><Fig kind="architecture"/><p>一次运行的工作量通常固定。局部预测可以覆盖数千拍，其中 DMA 与 PARAM 的部分预测可重算；外层只登记关键边沿。局部推进次数与实际硬件忙碌周期需要分别读取。</p>
<h4>3.4　先对齐终点，再比较指标</h4><Fig kind="windows"/><p className="ts-formula">T = max(t<sub>store_retired</sub>) − min(t<sub>entry_accepted</sub>)</p><p>资源归因按同一 <code>(core_id, module)</code> 分别合并 Busy 和 Wait 区间。不同模块可以同时忙碌，同一模块的等待原因也可能交叠。</p><Fig kind="union"/><table><caption>模型层次间的周期差值</caption><tbody>{sources[3][2].split("\n").map(s=>{const [field,formula]=s.split(" = ");return <tr key={field}><th>{field}</th><td>{formula}</td></tr>})}</tbody></table><p>相邻模型的差值还需独立证据才能归因到硬件开销。TraceInterval 记录区间并可用 repeat/stride 压缩；TraceMilestone 记录事件边沿。</p></div></details>}
function App(){const [mount,setMount]=useState<HTMLElement|null>(null);
useEffect(()=>{const observer=new MutationObserver(()=>{const article=document.querySelector("article[data-chunk-key='tarsim/chapter-3/3']");const footer=article?.querySelector(":scope > footer");if(!footer)return;const slot=document.createElement("div");footer.before(slot);observer.disconnect();setMount(slot)});observer.observe(document.getElementById("root")!,{childList:true,subtree:true});return()=>observer.disconnect()},[]);
useEffect(()=>{if(!mount)return;const go=()=>mount.scrollIntoView({block:"start"});go();const timer=setTimeout(go,350);return()=>clearTimeout(timer)},[mount]);
return <><FocusReader appearance="mist" host={host}/>{mount&&createPortal(<Output/>,mount)}</>}
createRoot(document.getElementById("root")!).render(<App/>);
