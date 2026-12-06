import React from "react";
import {messages,phases} from "./data";

// All dimensions are layout units. Only the interval example below has a numerical time scale.
export function Flow(){return <div className="ts-flow">{phases.map(([name,description],i)=><div key={name}><small>Phase {i}</small><b>{name}</b><span>{description}</span></div>)}</div>}

const participants=["CoreController","CSM","Shared DMA","Compute Engine","VMEM Calendar"];
const labels=["消耗依赖信用","依赖就绪","提交 Load","Load 退休","准入后预演 Job","发布 VMEM 访问","可选：预取下一 SL","查询 Bank / 回放数据流","输入捕获、输出提交、Job 退休","提交 Store","Store 退休","Entry 允许时发同步信号"];
export function Sequence(){const x=(n:number)=>68+n*130;return <div className="ts-scroll" tabIndex={0} aria-label="SL 模块时序图，可横向滚动"><svg role="img" aria-label="五模块十二条消息，自上而下读取" className="ts-sequence" viewBox="0 0 656 600">
<defs><marker id="ts-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L8 4L0 8Z" fill="currentColor"/></marker></defs>
{participants.map((p,i)=><g key={p}><line className="ts-guide" x1={x(i)} x2={x(i)} y1="38" y2="576"/><rect className="ts-node" x={x(i)-59} y="5" width="118" height="32" rx="4"/><text x={x(i)} y="26">{p}</text></g>)}
{messages.map(([from,to],i)=>{const a=x(participants.indexOf(from)),b=x(participants.indexOf(to)),y=76+i*44;return <g key={i}><line x1={a} x2={b} y1={y} y2={y} stroke="currentColor" strokeDasharray={[1,3,8,10].includes(i)?"5 4":undefined} markerEnd="url(#ts-arrow)"/><text className="ts-edge-label" x={(a+b)/2} y={y-7}>{labels[i]}</text></g>})}</svg></div>}
export function Architecture(){return <div className="ts-scroll" tabIndex={0} aria-label="仿真执行架构图"><svg className="ts-arch" role="img" aria-label="工作计划提供约束，局部求解器预测未来，事件核推进宏观状态" viewBox="0 0 590 265"><rect className="ts-zone" x="8" y="10" width="574" height="246" rx="8"/>
<rect className="ts-node" x="28" y="83" width="145" height="75" rx="6"/><text x="100" y="112">WorkPlanIR</text><text x="100" y="138">几何 · 依赖 · 工作量</text>
<path className="ts-edge" d="M173 120H202V58H236" markerEnd="url(#arch-arr)"/><rect className="ts-node" x="240" y="25" width="312" height="64" rx="6"/><text x="396" y="52">局部求解器</text><text x="396" y="75">Beat / Cycle 预演与资源区间</text>
<path className="ts-edge" d="M396 89V160" markerEnd="url(#arch-arr)"/><text x="454" y="130">关键事件边沿</text><rect className="ts-node" x="240" y="165" width="312" height="70" rx="6"/><text x="396" y="193">EventKernel</text><text x="396" y="218">宏观时钟 · 授权 · 退休 · 同步</text><defs><marker id="arch-arr" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0L8 4L0 8Z" fill="currentColor"/></marker></defs></svg></div>}
export function Overlap(){return <div className="ts-pairs">{["target_rtl","spec_ideal"].map((mode,i)=><div key={mode}><b>{mode}</b><div className={"ts-bars mode"+i}><span>前 SL · Store</span><span>后 SL · Compute</span></div><small>{i?"输出槽可证明分离时允许交叠。":"前 Store 组退休后才启动后续计算。"}</small></div>)}</div>}
export function Windows(){return <div className="ts-windows"><small>首次 Entry 被接受</small><div><b>执行周期</b><span>最后 Store 退休</span></div><div><b>归因窗口</b><span>cluster_drained</span></div></div>}
export function Union(){return <div className="ts-union">{[["Busy A",1,5],["Busy B",3,7],["时间并集",1,7]].map(([label,a,b])=><div key={label}><small>{label}</small><div>{Array.from({length:12},(_,i)=><i key={i} data-on={i>=Number(a)&&i<Number(b)}>{i}</i>)}</div></div>)}</div>}
