# 双线路与实测

推荐使用发行包中的 `origin-auto.js`。脚本需要两条已有线路和一个明确列出候选项的手动选择组。它保留原有规则，把 Origin Auto 追加为手动选择组的一个选项。使用时在客户端选择它。安装和撤回详见 [中文指南](https://github.com/Furinasd/origin-net-doctor/blob/main/docs/start.md)。

Origin Check 按次序通过两条线路检查 Cloudflare，Origin Auto 使用 Google 检查该组和两条线路。Mihomo 在外层没有可用成员时会返回首项，首项正是独立检查的内层组。两个探测目标都失效时，应用仍会分别检查线路结果，不会因为有一个名称就显示健康。两个组都没有直连候选。检查状态只反映检测目标。

`dual.py` 是兼容 0.4.0 的独立单目标生成器，使用 `python3 dual.py '入口一' '入口二'` 生成 YAML 可用的 JSON 片段。它不包含第二检测目标，日常建议使用扩展脚本。

## 开发验证

从源码仓库根目录运行，需 Node、Python 项目依赖和 Mac 已安装的 Mihomo。不会读取现有客户端配置。

```sh
node plugin/test.cjs
OND_TEST_MIHOMO='/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo' \
  .venv/bin/python -B resilience/test_dual.py -v
```

测试从实际扩展脚本生成策略组，使用 macOS 的 sandbox-exec 把独立核心限制到回环地址。测试采用临时目录、两个合成代理和本地 HTTP 目标，禁用测试实例的 TUN 和 DNS，间隔缩短为 1 秒。核对首选、备用接管、主目标同时故障、双线失败、逐步恢复时的真实转发和应用判定。未指定核心路径时明确跳过该项。

如需在本机验证通知，可将上面集成测试的环境变量 `OND_CANARY` 指向新的临时文件。测试将三次匿名观测写入该文件。将它作为应用可执行文件 `--verify-notification` 的标准输入。此操作会触发系统授权并发送一条静音的 [Canary]，获取送达记录并移除该条通知。测试后删除临时文件。合成代理的结果不代表用户网络的可用率。
