# 32 版本化可选字体缓存

Status: ready-for-agent
Priority: P1
Blocked by: none

## 当前行为

五个可选中文字体文件合计 53,054,674 B，单文件 7,518,568–13,542,336 B。[reading-fonts.css:1–28](../../../ui/apps/standalone/src/reading-fonts.css#L1) 用稳定的 /fonts 路径；Host 只给匹配 /assets/ 指纹的路径长期缓存，其余发 no-store。浏览器按所用字族字重拉取，有 font-display:swap 与特定 local 回退。[host/server.py:119–124](../../../host/server.py#L119)。

## 验收

版本化字体 URL 后开启 immutable，按语言/字重尝试 unicode-range；分别测首次与重新打开、实际选用字体、汉字覆盖和布局跳移。53 MB 是五个产物总量，不能当每次打开流量。
