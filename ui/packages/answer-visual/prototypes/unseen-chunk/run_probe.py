"""One live stream, read-only Focus backend, browser paint measured separately."""
import base64, inspect, json, pathlib, queue, subprocess, sys, tempfile, threading, time, urllib.request
from graphlib import TopologicalSorter
import websocket
ROOT=pathlib.Path.cwd()
sys.path.insert(0,str(ROOT))
from host.backends.codex import CodexBackend

out=pathlib.Path(sys.argv[1])
refs={key:inspect.getdoc(getattr(TopologicalSorter,key)) for key in ("prepare","get_ready","done")}
name="graphlib"
if len(sys.argv)>2 and sys.argv[2]=="pool":
 import concurrent.futures.process as process
 name="ProcessPoolExecutor"
 text=process.__doc__.split("Executor.submit() called:",1)[1]
 submit,tail=text.split("Local worker thread:",1)
 worker,children=tail.split("Process #1..n:",1)
 refs={"Executor.submit":submit.strip(),"Local worker thread":worker.strip(),"Process 1..n":children.strip()}
source="\n\n".join("**"+key+"**\n\n"+value for key,value in refs.items())
html='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Focus · 新材料试读</title><link rel="stylesheet" href="unseen-chunk.css"><style>html,body,#root{height:100%;margin:0}#explanation{margin:24px 0;padding:16px;border-top:1px solid #aaa}#explanation svg{max-height:320px}#explanation p{line-height:1.65}</style><body><div id="root"></div><script>window.sourceText='+json.dumps(source)+'</script><script src="unseen-chunk.js"></script></body></html>'
html=html.replace("window.sourceText=", "window.sampleTitle="+json.dumps(name)+";window.sourceText=")
page=out/(name+".html")
page.write_text(html,encoding="utf-8")
tmp=pathlib.Path(tempfile.mkdtemp())
browser=subprocess.Popen([r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe","--headless","--disable-gpu","--no-first-run","--remote-debugging-port=0","--user-data-dir="+str(tmp),"about:blank"],stderr=subprocess.DEVNULL)
backend=CodexBackend(tmp,purpose="candidate",tools=[])
backend.bounded_submission=True
def now():return time.time_ns()/1e6
try:
 for _ in range(100):
  if (tmp/"DevToolsActivePort").exists():break
  time.sleep(.1)
 port=(tmp/"DevToolsActivePort").read_text().splitlines()[0]
 pages=json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://127.0.0.1:"+port+"/json/list"))
 ws=websocket.create_connection(next(x["webSocketDebuggerUrl"] for x in pages if x["type"]=="page"),suppress_origin=True)
 idx=0
 def call(method,params=None):
  global idx
  idx+=1;ws.send(json.dumps(dict(id=idx,method=method,params=params or {})))
  while True:
   r=json.loads(ws.recv())
   if r.get("id")==idx:return r["result"]
 def ev(s):return call("Runtime.evaluate",dict(expression=s,returnByValue=True))["result"].get("value")
 call("Emulation.setDeviceMetricsOverride",dict(width=1000,height=980,deviceScaleFactor=1,mobile=False))
 call("Page.navigate",dict(url=page.as_uri()))
 for _ in range(100):
  if ev("typeof publishBlocks==='function'"):break
  time.sleep(.1)
 ev("""new MutationObserver((m,o)=>{const svg=document.querySelector('#explanation figure svg');if(svg){o.disconnect();svg.scrollIntoView({block:'center'});requestAnimationFrame(()=>requestAnimationFrame(()=>{const r=svg.getBoundingClientRect();if(r.bottom>0&&r.top<innerHeight)window.firstFigure=Date.now()}))}}).observe(document.body,{subtree:true,childList:true})""")
 prompt="""只使用以下来源，写一份中文精读讲解。自行选择纯文字、流程图或定量图及图文顺序；图能解释关系才画。输出 NDJSON，每个独立的正文或图块一行，禁止 Markdown 围栏、工具调用和额外文字。正文格式 {"type":"text","text":"..."}。流程图格式 {"type":"flow","id":"...","title":"...","arrowMeaning":"...","nodes":[{"id":"a","label":"..."}],"edges":[{"from":"a","to":"b","relation":"...","evidenceId":"来源键"}]}，最多6节点，8条边。定量图格式 type=chart, id,title,chartType(bar或line),condition,series:[{name,points:[{method,metric,unit,value,row,column,evidenceId}]}]。只有可比的实测表格数据才用定量图。讲清关键前提与一个容易误读的条件。\n来源："""+json.dumps(refs,ensure_ascii=False)
 backend.open_session(None,instructions="你是技术文档的编辑。只向调用方输出指定协议。")
 backend.deadline=time.monotonic()+120
 inbox=queue.Queue()
 def collect():
  while True:
   event=backend.events.get()
   inbox.put((now(),event))
   if event["method"] in ("transport/error","turn/completed"):break
 threading.Thread(target=collect,daemon=True).start()
 start=now(); backend.start_turn(prompt=prompt)
 blocks=[]; receipt=[]; pending=""; first_delta=None; last_delta=None
 def accept(line,stamp):
  if not line.strip():return
  b=json.loads(line)
  if b["type"]=="flow":
   assert all(e["evidenceId"] in refs for e in b["edges"])
  blocks.append(b);receipt.append([b["type"],round(stamp-start)])
  ev("publishBlocks("+json.dumps(blocks)+")")
 while True:
  stamp,event=inbox.get(timeout=120)
  kind=event["method"];p=event["params"]
  if kind=="message/delta":
   if first_delta is None:first_delta=stamp
   last_delta=stamp;pending+=p["delta"]
   while "\n" in pending:
    line,pending=pending.split("\n",1);accept(line,stamp)
  elif kind=="turn/completed":
   if p["status"]!="completed":raise RuntimeError(p)
   accept(pending,stamp);end=stamp;break
  elif kind=="transport/error":raise RuntimeError(p)
 for _ in range(15):
  if ev("window.firstFigure"):break
  time.sleep(.05)
 paint=ev("window.firstFigure")
 report=dict(model=backend.actual_model,firstDeltaMs=round(first_delta-start),lastDeltaMs=round(last_delta-start),completedMs=round(end-start),firstFigurePaintMs=round(paint-start) if paint else None,blocksReceivedMs=receipt,blocks=blocks,source=refs)
 (out/(name+"-run.json")).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
 ev("document.querySelector('#explanation').scrollIntoView({block:'start'})");time.sleep(.2)
 (out/(name+"-result.png")).write_bytes(base64.b64decode(call("Page.captureScreenshot")["data"]))
 page.write_text(html.replace("</body>","<script>const timer=setInterval(()=>{if(window.publishBlocks){clearInterval(timer);publishBlocks("+json.dumps(blocks).replace("<","\\u003c")+")}},30)</script></body>"),encoding="utf-8")
 print(json.dumps({k:v for k,v in report.items() if k not in ("blocks","source")}))
finally:
 backend.close()
 browser.terminate()
