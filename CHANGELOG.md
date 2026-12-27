# Changelog · 版本记录

## 0.1.1

### English

- The dashboard and standalone task console now open in English. Choose **中文** or **English** in the header to switch languages. The browser remembers your choice.
- Navigation, forms, charts, and review controls follow the selected language. Task names, dataset samples, and model outputs keep their original text.
- The [English README](README.md) and [Chinese README](README.zh-CN.md) link to each other and show the dashboard, score trends, and experiment results in the corresponding language.

### 简体中文

- 工作台和独立任务控制台默认使用英文。点击右上角的 **中文** 或 **English** 即可切换语言，浏览器会记住选择。
- 导航、表单、图表和审核操作随语言切换。任务名称、数据集样本和模型输出保留原文。
- [英文 README](README.md) 和 [中文 README](README.zh-CN.md) 可双向切换，各自展示对应语言的工作台、评分趋势和对照实验截图。

## 0.1.0

首次源码发行，面向独立部署和开发验证。

- 通过 MCP 或工作台把 Skill 发布至 Langfuse，按具体版本部署任务。
- 在单个 Docker 服务中运行工作台、Temporal 开发服务、执行节点与 Pi，支持 API、手动和定时触发。
- 支持版本评分回读、趋势、数据集、双版本实验和独立复核。复核结果不会自动改变生产标签。
- 任务升级采用新建任务和显式切换，保留旧任务用于回退。单机演示不提供多用户认证。
