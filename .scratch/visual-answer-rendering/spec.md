# 阅读输出的只读可视化

[定稿设计及验收门槛](../../docs/design/visual-answer-rendering.md)

发布实施票时，用户确认将逐段精读纳入正式接入范围。文章对话先跑通生成、证据核验和展示，精读复用这条链路，只适配小段的输出时机、身份和证据范围。图形类型共用一组契约、组件和验收样例。原设计的独立原型门槛继续适用。

[工程实现、实测数据与试用范围](evaluation/acceptance.md)。在启动 Focus Host 前设置 `FOCUS_ANSWER_VISUALS=1` 可试用；关闭后仍可阅读既有正文。
