# Origin Net Doctor

在 Mac 菜单栏看当前线路。打开窗口，可以看到首选和备用线路是否可用、最近的切换，以及此刻能否访问两个测试网站。

[下载 Apple Silicon 测试版](https://github.com/Furinasd/origin-net-doctor/releases/tag/v0.4.0) · [开始使用](docs/start.md) · [版本验收](docs/release-0.4.0.md)

![Origin 浅色主窗口，使用合成示例线路和时间](docs/preview.png)

*界面预览使用合成数据。*

## 日常使用

- 已接入兼容双线路组时，打开 App 即可。点右上角的切换记录查看本次运行的变化。关闭窗口会保留菜单栏，按 ⌘Q 完全退出。
- 首次接入可在“更多 → 接入双线路”生成本地策略。复制到网络客户端的配置副本并选用该组。也可使用[独立工具](resilience/README.md)。
- 网络客户端执行切换。应用读取 Clash Verge 的本机 Unix socket，识别名为 Origin Auto 的双入口 fallback 组及兼容的旧助手组合。它不安装系统服务，不接管节点，也不依赖任何第三条线路。
- 新组通过同一目标检查两条线路。测试站点或共用服务器出问题时，两条检查都可能失败。连接状态描述组内检测，无法代表每个应用或证明断流根因。
- 开启本应用提醒需 macOS 许可。连续两次观察到同一变化才发出提醒。旧助手管理提醒期间，本应用保持安静。
- 点击“检查连接”会请求 Google 和 Cloudflare 的 204 端点。只返回耗时和结果，不保存响应正文。切换记录只保留在内存中，最多 30 条。

旧版诊断工作台已移到“更多 → 高级诊断”。原有快照、设备配置、有限留证、历史报告与实验室仍可用。实际采集只读，修复只影响工具在回环地址创建的实验服务。历史存在本机用户目录中，导出前请检查设备和网络信息。

## 从源码构建

在 Apple Silicon Mac 上准备 Python 3.12、Node.js 24、pnpm 和 Xcode 命令行工具。桌面发行包已内置运行时。以下命令用于开发。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.lock -r desktop/requirements-build.txt
.venv/bin/python -m pip install -e '.[dev]'
(cd frontend && pnpm install --frozen-lockfile && pnpm build)
.venv/bin/python -m pytest
.venv/bin/ond ui --open-browser
```

退出本地服务后，可用以下命令打包。独立核心验证见[双线路说明](resilience/README.md)。

```sh
.venv/bin/python desktop/build.py
.venv/bin/python desktop/package.py
```

在 dist 生成应用、ZIP 和 SHA-256。签名方式为本机 ad-hoc，未进行 Developer ID 签名和 Apple 公证。没有其他设备的兼容性结论。

## 高级诊断

CLI 支持 `ond capabilities`、`ond snapshot --config examples/snapshot.json`、`ond probe` 和 `ond report`。示例未包含控制入口和真实 SSH 别名。运行主机与被诊断设备分开，本机请求只代表本机。未显式指定代理时，流量仍可能经过 TUN。采集完成只描述工具执行结果。

[界面和 API](docs/ui-contract.md) · [产品范围](PRODUCT.md) · [设计](DESIGN.md)
