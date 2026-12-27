# 参与 AgentPier

请基于独立分支提交小范围变更。先用合成数据增加能复现问题的测试，再提交实现。说明变更原因、兼容性、验证方法及未覆盖的场景。

```sh
python3 -m unittest discover -s tests
python3 tests/platform_gateway.py
node tests/review_ui.cjs
```

第二项依赖 OpenSSL、Node.js 和本机回环连接。第三项需要 Chrome 与 playwright-core，详见 README。涉及容器启动、调度或模型运行时的修改，请同时验证隔离容器中的故障恢复。不要用真实业务数据、密钥或付费调用作为默认测试前提。

仅提交本人有权贡献的内容，并遵守仓库的 Apache-2.0 许可证。安全问题请按 [SECURITY.md](SECURITY.md) 反馈。
