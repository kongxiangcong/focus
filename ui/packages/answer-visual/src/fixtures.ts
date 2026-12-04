export const scope = {
  sourceId: "paper",
  bundleVersion: "v1",
  discussionId: "d1",
  messageId: "m1",
  answerRevision: "r1",
};
export const special = '方法 "A"\\B\n🚀 \u2028 @Name()';
export const chart = {
  id: "accuracy",
  type: "chart",
  chartType: "bar",
  title: "准确率",
  condition: "同一测试集",
  series: [
    {
      name: "准确率",
      points: [
        {
          method: special,
          metric: "准确率",
          unit: "%",
          value: "92.10",
          row: "A",
          column: "准确率 (%)",
          evidenceId: "e1",
        },
        {
          method: "方法乙",
          metric: "准确率",
          unit: "%",
          value: null,
          row: "B",
          column: "准确率 (%)",
          evidenceId: "e2",
        },
        {
          method: "方法丙",
          metric: "准确率",
          unit: "%",
          value: "95.00",
          row: "C",
          column: "准确率 (%)",
          evidenceId: "e3",
        },
      ],
    },
  ],
} as const;
export const flow = {
  id: "pipeline",
  type: "flow",
  title: "处理流程",
  arrowMeaning: "向下一步提供输入",
  nodes: [
    { id: "a", label: "准备" },
    { id: "b", label: "编码" },
    { id: "c", label: "过滤" },
    { id: "d", label: "汇总" },
  ],
  edges: [
    { from: "a", to: "b", relation: "发送文本", evidenceId: "e4" },
    { from: "a", to: "c", relation: "发送索引", evidenceId: "e5" },
    { from: "b", to: "d", relation: "提交编码", evidenceId: "e6" },
    { from: "c", to: "d", relation: "提交结果", evidenceId: "e7" },
  ],
} as const;
export const record = (blocks: readonly unknown[]) => ({
  schemaVersion: 1,
  ...scope,
  blocks,
});


export const trend = {
  ...chart,
  id: "epochs",
  chartType: "line",
  title: "准确率随训练轮数变化",
  series: [{
    name: "同一方法",
    points: ["81.00","84.30",null,"90.50"].map((value, i) => ({
      ...chart.series[0].points[0], method: String(i+1)+" 轮", row: String(i+1)+" 轮",
      evidenceId: "trend"+i, value
    }))
  }]
};
