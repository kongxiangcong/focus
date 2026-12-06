// Three close-reading compositions for the same TarSim chunk. Static fixture only.
import React, {useEffect,useState} from "react";
import {createRoot} from "react-dom/client";
import {createLibrary,defineComponent,Renderer} from "@openuidev/react-lang";
import {z} from "zod";
import {titles,phases,sources,questions,intros} from "./data";
import "./prototype.css";

function PhaseClock(){return <figure><figcaption>同一模拟拍 <small>Cycle N · 按优先级处理</small></figcaption><ol className="phases">{phases.map(([name,desc],i)=><li key={name}><span>{i}</span><b>{name}</b><p>{desc}</p></li>)}</ol><footer>零控制延迟模型。真实 RTL 需按寄存时序与握手边界判断。</footer></figure>}
function Rails(){return <figure><figcaption>跨 SL 的计算准入 <small>逻辑次序 · 无周期刻度</small></figcaption>{["target_rtl","spec_ideal"].map((mode,i)=><div className="rail" key={mode}><b>{mode}</b><div className={"bars "+(i?"over":"")}><span>前 SL · Store</span><span>后 SL · Compute</span></div><small>{i?"可证明输出槽分离时，两个阶段允许交叠。":"等待前 Store 组退休后，后续计算才能启动。"}</small></div>)}</figure>}
function Layers(){return <figure><figcaption>同一个 Job 的三种时间信息</figcaption>{[["工作量","WorkPlanIR","几何与执行约束在一次运行内通常固定。"],["预测","Local solver","DMA 与 PARAM 的部分区间可重算；宽端口计算多在发布时冻结。"],["推进","EventKernel","在关键边沿更新授权、退休、槽位与同步状态。"]].map(([k,id,d])=><div className="layer" key={k}><b>{k}</b><div><code>{id}</code><p>{d}</p></div></div>)}</figure>}
function Windows(){return <figure><figcaption>两个观察窗口 <small>共同起点 · 终点可重合</small></figcaption><div className="windows"><small>首次 Entry 接受</small><div className="track"><strong>执行周期</strong><span>最后 Store 退休</span></div><div className="track long"><strong>资源归因</strong><span>Cluster 排空</span></div></div><footer>横向距离仅表达事件先后。归因窗口右端开放。</footer></figure>}
const graphs=[PhaseClock,Rails,Layers,Windows];
const diagram=defineComponent({name:"ReadingDiagram",description:"TarSim static semantic figure",props:z.object({section:z.number().int().min(0).max(3)}),component:({props})=>{const G=graphs[props.section];return <G/>}});
const library=createLibrary({root:"ReadingDiagram",components:[diagram]});
function Diagram({i}:{i:number}){return <Renderer library={library} response={"root = ReadingDiagram("+i+")"} isStreaming={false}/>}
function Notes({i}:{i:number}){if(i===0)return <p><code>EventKernel.cancel()</code> 只改尚未触发的事件。DMA 或 PARAM 预测改变后，未来的退休时刻可以重排。</p>;
if(i===1)return <><p><code>_lookahead</code> 前瞻一个 SL。<code>_load_blocker</code> 与 <code>_entry_alias_safe</code> 检查槽位与别名。计算准入后，<code>_offer_job / job_request()</code> 通常在 ISSUE 前完成局部预报。</p><p>读图 3-1 时，沿依赖就绪、Load 退休、计算预测、VMEM 访问发布、Store 退休追踪。预取可提前；Compute 完成、数据写回和资源退休分别观察。</p></>;
if(i===2)return <p><code>replay_flow</code>、<code>replay_vector_pass</code>、<code>gemm_transfer</code> 和 BSE 预演属于局部预测。Trace 中记录了多少次推进，不能直接换算成硬件忙碌周期。</p>;
return <><div className="formula" aria-label="端到端周期公式">T = max(t<sub>store_retired</sub>) − min(t<sub>entry_accepted</sub>)</div><p>对同一组 <code>(core_id, module)</code>，Busy 与 Wait 分别取区间并集。不同模块可以同时忙碌，同一模块的等待原因也可能交叠。</p><details><summary>三个差距字段与 Trace</summary><pre>{sources[3][2]}</pre><p>{sources[3][3]}</p></details></>}
const names=["连续讲读","原文对照","图解手册"];
function useVariant(){const read=()=>Math.max(0,["A","B","C"].indexOf(new URL(location.href).searchParams.get("variant")||"A"));const [v,set]=useState(read);function change(n:number){const u=new URL(location.href);u.searchParams.set("variant","ABC"[n]);history.replaceState(null,"",u);set(n)}
useEffect(()=>{const key=(e:KeyboardEvent)=>{if((e.target as HTMLElement).closest("input,textarea,[contenteditable=true]"))return;if(["ArrowLeft","ArrowRight"].includes(e.key)){e.preventDefault();change((v+(e.key==="ArrowRight"?1:2))%3)}};window.addEventListener("keydown",key);return()=>window.removeEventListener("keydown",key)},[v]);return [v,change] as const}
function App(){const [v,change]=useVariant();const [open,setOpen]=useState(true),[picked,pick]=useState(0),[original,setOriginal]=useState(false),[frames,frame]=useState(4);
useEffect(()=>{if(frames===4)return;const timer=setTimeout(()=>frame(frames+1),650);return()=>clearTimeout(timer)},[frames]);
function evidence(i:number){setOriginal(true);requestAnimationFrame(()=>document.getElementById("source-"+i)?.scrollIntoView({block:"start"}))}
const cite=(i:number)=><button className="cite" onClick={()=>evidence(i)}>↗ 原文 3.{i+1}</button>;
const art=(i:number)=>i<frames?<Diagram i={i}/>:<div className="placeholder">正在排版图块…</div>;
const content=(i:number)=><><p>{intros[i]}</p>{art(i)}<Notes i={i}/>{cite(i)}</>;
return <><header><strong>FOCUS</strong><span>逐段精读</span><small>TarSim / 第 3 章</small></header><main><div className="meta">TarSim <span>／</span> 技术文档</div><h1>时序推进与执行生命周期</h1><div className="source"><b>原文 · 3.1–3.4</b><p>{sources[0][0]}</p><button onClick={()=>setOriginal(!original)}>{original?"折叠原文":"查看完整小段"} {original?"↑":"↓"}</button>{original&&sources.map((ps,i)=><section id={"source-"+i} key={i}><h3>3.{i+1}　{titles[i]}</h3>{ps.map((p,j)=><p key={j}>{p}</p>)}</section>)}</div><div className="toolbar"><button aria-expanded={open} onClick={()=>setOpen(!open)}>{open?"收起讲解 ↑":"梳理这段 ↓"}</button>{open&&<button onClick={()=>frame(0)}>重播图块提交</button>}</div>{open&&<article className={"layout v"+v}>
{v===0&&questions.map((q,i)=><section key={q}><small className="eyebrow">3.{i+1}　{titles[i]}</small><h2>{q}</h2>{content(i)}</section>)}
{v===1&&<><h2>原文与讲解</h2>{questions.map((q,i)=><section className="parallel" key={q}><aside><small>3.{i+1} · 原文摘录</small><blockquote>{sources[i][[2,6,3,1][i]]}</blockquote>{cite(i)}</aside><div><h3>{q}</h3><p>{intros[i]}</p>{art(i)}<Notes i={i}/></div></section>)}</>}
{v===2&&<><h2>从图里读这一章</h2><div className="atlas"><nav aria-label="按主题看图">{titles.map((s,i)=><button key={s} aria-pressed={picked===i} onClick={()=>pick(i)}>3.{i+1}　{s}</button>)}</nav><section><h3>{questions[picked]}</h3>{art(picked)}<p>{intros[picked]}</p><Notes i={picked}/>{cite(picked)}</section></div></>}
</article>}</main><div className="picker"><button aria-label="上一方案" onClick={()=>change((v+2)%3)}>←</button><span><small>原型</small> {"ABC"[v]} · {names[v]}</span><button aria-label="下一方案" onClick={()=>change((v+1)%3)}>→</button></div></>}
createRoot(document.getElementById("root")!).render(<App/>);
