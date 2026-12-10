# 21 减轻来源与专题搜索

Status: ready-for-agent
Priority: P1
Blocked by: none

## 当前行为

`search_source` 和 `search_topic` 对每个词重新 casefold 当前行，后者按专题顺序打开每篇全文并求 heading path。对命中少或无命中的查询扫描更深；已有 limit 命中后早停。[.agents/core/reading_workspace.py:1417,1610](../../../.agents/core/reading_workspace.py#L1417)。

## 验收

每行归一化一次；根据真实查询频率决定是否为每个版本缓存 folded 行/heading。保留子串、Unicode、顺序、原始行号与早停，分别测首命中、末命中和无命中，避免用 FTS 分词改变既有匹配。
