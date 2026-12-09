# 27 合并滚动与书签采样

Status: ready-for-agent
Priority: P1
Blocked by: none

## 当前行为

对话正文在每次 scroll 更新 PDF 页号、当前章节、手动书签；PDF 分支重复调用 blockAtReadingLine，内部每次 querySelectorAll 全部正文块后才二分几何。页号映射过滤 PDF blocks；书签每次同步读写 localStorage，远端只合并在途请求。[ConversationReader.tsx:51,453–476,628–640,1071–1077](../../../ui/packages/reader-ui/src/ConversationReader.tsx#L51)、[source-position.ts:16–29](../../../ui/packages/reader-ui/src/source-position.ts#L16)、[http-reader-host.ts:396–413](../../../ui/apps/standalone/src/adapters/http-reader-host.ts#L396)。

## 验收

每动画帧采样一次并共享选中块，缓存按版本更新的节点列表和行到页索引；本地/远端书签按停滚与离开时合并。核验跨页、键盘、切中英、隐藏/恢复、证据跳转不改手动书签，记录掉帧与 POST 数。
