# 01: 做好共用的只读可视化组件和渲染器

**What to build:** 用固定样例演示一份版本化图块数据如何在阅读窄栏呈现为静态图形。调用方提供数据与正文，组件独立于文章对话和精读状态。

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

**Delivery:** 已完成只读渲染原型和工程预检。

- [x] 用 pnpm 发布包验证 React 19 与 TypeScript 兼容性。将受限 JSON 图块映射为 OpenUI Lang，用同一只读组件库演示柱状、折线、分支流程、双图组合和空图块。
- [x] 渲染前检查实际解析树，仅接受已注册组件、常量及预期引用。特殊字符和 Unicode 往返一致；未知版本、类型错误、超出设计上限或渲染异常均可阅读原正文。
- [x] 桌面窄栏及手机上标题、单位、图例和引用清晰；缺测留空，长标签可换行，辅助技术可读取等价数据表或节点与边列表。
- [x] 懒加载图形代码，测量 gzip 首包增量 ≤10 KiB、异步增量 ≤150 KiB。记录可复现的构建和预检结果；SDK 未达门槛时提交原生 React 备选供决策，再决定正式接入。

## 原型实测（2026-12-02）

在 `a93bcc3` 的独立工作树上使用 npm 发布的 `@openuidev/react-lang` 与 `@openuidev/lang-core` 1.2.0，React 19.2.8、TypeScript 5.9.3、Vite 7.3.6。只读原型通过工程门槛，可供 02 接入。原型不产生模型调用。

在已按冻结锁文件安装依赖的基线检出（a93bcc3）和当前检出之间比较正式构建。将下方绝对路径替换为基线目录，从当前仓库根目录执行：

```sh
pnpm install --frozen-lockfile
pnpm --filter @focus/answer-visual typecheck
pnpm --filter @focus/answer-visual test
pnpm --filter @focus/answer-visual measure /absolute/path/to/a93bcc3-checkout
pnpm --filter @focus/answer-visual exec vite
```

- 本地样例入口包含柱状图、按训练轮数的折线、带分支与汇合的流程、双图及仅正文。浏览器测试在 320、390、500 CSS px 宽下覆盖五种样例，页面无横向溢出或脚本异常。辅助技术等价内容为 HTML 表格、节点清单和有向边清单。未招募读者，未进行屏幕阅读器人工测试。
- 传入的 v1 记录按固定字段及上限核验，身份逐项比对。编译器仅生成固定名称和有序引用，对图块 JSON 进行字符串字面量编码，使用发布包的 tokenize、split 与 parseExpression 在挂载 Renderer 前逐一比对整棵表达式树与预期原值。没有注册动作、查询、HTML 或外部资源组件。
- 五项行为测试覆盖真实 Renderer 的特殊字符及 Unicode 往返、精确小数文本、缺测、引用回调、双图顺序、显示回报、未知结构/超限/跨修订拒收、长标签及渲染失败后的正文和恢复。
- 配对 Vite 构建使用真实 standalone 阅读入口。测量脚本仅在启用组的构建内将读者根组件包入公用组件，未修改正式入口。按 chunk 分别 gzip 后加总。原入口首包 361831 B，启用组 362693 B，增量 **862 B**；异步 JavaScript 从 0 增至 **64601 B**。正式接入后的首包和异步增量在票 03 复测。原型没有待决的原生替代选型。
