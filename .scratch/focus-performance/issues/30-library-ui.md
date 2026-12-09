# 30 归集列表筛选与排序

Status: ready-for-agent
Priority: P1
Blocked by: none

## 当前行为

知识库 UI 每次上层重新渲染都过滤来源、拼接标题、统计；选专题后 sort 比较器内线性 indexOf；专题完成数通过 sources.filter 与 ids.includes 计算，同一行 title 和内容各调用一次。状态筛选按钮按各状态逐次扫描，在选题呈现行又 indexOf。[WorkspaceApp.tsx:537–548](../../../ui/apps/standalone/src/WorkspaceApp.tsx#L537)（搜索 completedCount）、[library/LibraryPage.tsx:169–171](../../../ui/apps/standalone/src/library/LibraryPage.tsx#L169)。

## 验收

用源 ID 到顺序/状态的 Map 与按域 memo 一次归集，查询词只归一化一次，隐藏路由跳过。以 100/1000/10000 条来源比较输入延迟，确保拖排次序、未分组计数及可见故障不变。
