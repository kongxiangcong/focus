# 43 复用在途段落讲解

Status: ready-for-agent
Priority: P2
Blocked by: 35

## 当前行为

**讲解重复请求**。请求讲解在 Host 锁内 review、组 pack、取消同一段正在运行的生成，随后才判断缓存；两个相同的非 force 请求可能取消并重新提交。同段不同问题和强制重算本应互相替换。（[host/service.py:2827,2859](../../../host/service.py#L2827)）

## 验收

按段落修订、版本、pack hash 和问题识别相同在途任务；让重试/多客户端附着同一任务并回放已发块，保留 force 和不同问题的替换语义。测试双请求、部分块已发送、切源、取消与迟到回执。
