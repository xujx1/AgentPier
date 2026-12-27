# 外部依赖和模型

本仓库分发项目源码、合成示例与依赖清单。第三方软件、服务和模型各自适用其对应条款。发行源码不包含运行时安装包、基础镜像、模型权重或访问凭据。

|组件|版本与来源|
|---|---|
|Python 镜像|[Python 3.12 slim bookworm](https://hub.docker.com/_/python)，镜像摘要见 [Dockerfile](Dockerfile)|
|Python SDK 与依赖|含 [Temporal Python SDK](https://github.com/temporalio/sdk-python) 与 [cryptography](https://github.com/pyca/cryptography)，版本与校验值见 [Linux amd64 清单](runtime/engine/linux-amd64.txt)|
|调度|[Temporal CLI 1.11.0](https://github.com/temporalio/cli/releases/tag/v1.11.0)|
|本机推理|[Node.js](https://nodejs.org/) 与 [node-llama-cpp](https://github.com/withcatai/node-llama-cpp)，依赖声明见[引擎锁文件](runtime/engine/package-lock.json)|
|Pi|[Pi Agent Core](https://www.npmjs.com/package/@earendil-works/pi-agent-core)，依赖声明见 [Pi 锁文件](runtime/pi/package-lock.json)|
|问答模型|[SmolLM2 原始模型](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct) 的[第三方 GGUF 量化版本](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF)，文件和摘要见[准备脚本](scripts/prepare-runtime.sh)|

安装前请核对上游版本、许可与使用条件。若另外分发构建好的镜像、权重或预编译组件，请单独检查所带内容和声明。使用者自行选择接入的 Langfuse 项目、百炼服务及 MCP 客户端。
