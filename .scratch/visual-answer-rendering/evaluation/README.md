# 五篇论文的可视化验收样本

论文、出版社链接、PDF 页码、原表行列、指标和待核对的流程关系见 [papers.json](papers.json)。每篇取两个数据点与一句方法原文，用于比较题、流程题和概念题；另设缺少所问数据的反例。inputs 中的表格为人工选取的缩编样本，条件及单位按原文整理。这里测的是阅读回答链路，全文 PDF 解析质量需另行验证。

## 复跑单个真实模型样本

把 papers.json 中五个出版方 PDF 下载至一个独立目录，分别命名为 He.pdf、Hu.pdf、Szegedy.pdf、Tan.pdf、Sandler.pdf；[SHA256SUMS](SHA256SUMS) 固定了原文件。安装 Focus 的 Host 依赖，确保已经在 Focus 里选定可用的后端与模型。在仓库根目录执行以下命令，替换 PDF 目录。每次运行都会消耗当前模型配额。

```sh
PYTHONPATH=.agents:tests:. python3 .scratch/visual-answer-rendering/evaluation/trial.py He chart --pdf-dir /path/to/pdfs --visual
PYTHONPATH=.agents:tests:. python3 .scratch/visual-answer-rendering/evaluation/trial.py He chart --pdf-dir /path/to/pdfs
```

脚本核对 PDF 摘要，在临时知识库内发起正式文章对话，记录 Host 状态、首字时间、图块与派生用量；退出时移除这次运行的临时库。四种题型为 chart、flow、concept、missing。实验的独立冷启动失败保留在计数中；同题补测两臂共用实际通过验证的后端回执。运行环境、分母和测量口径见验收记录。

## 真人验收

流程审核由两位读者独立按页码核对原句、起点、终点与箭头含义，分别记录同意或具体错误，有分歧时保留两份判断。读者实验在桌面窄栏与手机各比较两种呈现方式，交叉分配题目和呈现顺序，避免同人先看答案再做相同题。每次记录匿名读者编号、题号、设备、呈现方式、顺序、正确与否及用时，按设备报告样本量、正确率和完成时间。真人参与前这些指标留空。
