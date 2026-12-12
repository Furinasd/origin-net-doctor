# 本机界面和接口

## 日常入口

默认路径与 #home 指向连接窗口。多数时间只需看 Mac 菜单栏。主界面按需加载 #overview 高级诊断，保留 #devices、#history、#lab、#settings。

- GET /api/connection 只读返回线路组状态、两个匿名角色、检测时刻、耗时、本次运行最近 30 条切换及旧助手是否活跃。未返回客户端名称、节点名或地址，不保存原始响应。未检测、结果过期及双线失败不展示健康。
- POST /api/connection/check 仅接受空 JSON 对象。并行验证两个固定网站，每个请求超时 5 秒。仅返回站点标签、耗时、结果与时间。
- 双线路生成器在前端本地运行，复制后交由用户的网络客户端应用。后台不接受订阅、任意探测地址或网络配置写入来执行双线路切换。

## 高级诊断

用户的新目标授权继续完成高级 UI、实用功能、本机验收及模拟故障—解决闭环，扩展原来的第一阶段范围。

实现：React + Vite 界面；Python 本机 HTTP 服务复用现有采集器，构建资产随 Python 包分发。只监听 127.0.0.1；UI 与 API 同源。实际扫描保持只读，修复仅作用于本工具创建的 loopback 实验服务。

## 视觉系统

设计规范见根目录 `DESIGN.md`。此前 workbench/lab 概念图不再作为视觉权威。高级页使用冷灰导航、灰蓝操作色、紧凑标题与可追溯结果；桌面显示主结果和上下文栏，窄屏保持全部入口。

页面：网络概况、设备与连接、诊断记录、故障演练、连接设置。所有统计来自实际数据或明确空状态。连接图表达配置关系；SSH 管理路径与应用流量路径分开。

## API

所有 JSON 响应 UTF-8，错误 `{error: string}`；POST/PUT 请求使用 `Content-Type: application/json` 和 `X-OND-Request: local-ui`。服务验证 Host 与 Origin；没有跨域开放。客户端 fetch 不需 token。会话、任务、实验和证据 id 为服务生成的 32 位 hex；设备标识由配置指定。

- `GET /api/bootstrap` → `{config, sessions, unreadable_sessions, labs, scenarios, baseline_id, jobs, recordings, capabilities:{platform,version,local_only:true}}`。
- `GET /api/config` → 完整 SnapshotConfig（没有密钥值，只有 secret_env 名称）。
- `PUT /api/config`，body SnapshotConfig → 保存后的配置。
- `POST /api/scans`，body `{}` → Job；异步运行保存配置所定义的快照。
- `POST /api/recordings`，body `{duration_seconds:1..3600,interval_seconds:1..300}` → Job；固定启动时配置，串行快照，轮次结束后等待间隔，到时完成当前轮次后停止，最多 120 轮。
- `POST /api/jobs/:id/stop`，body `{}` → 当前 Job；只停止连续留证，完成当前有界快照并保存。
- 留证 Job 的 `progress` 与 bootstrap.recordings 包含 id、status、started_at、completed_at、case_id、objective、duration_seconds、interval_seconds、session_ids、failed_requests、request_count、stop_requested。每轮及最终状态落盘。重新启动时原 running 记录标为 interrupted，不自动重启。
- `GET /api/jobs/:id` → Job `{id,kind,status:'queued'|'running'|'complete'|'error',created_at,result,error}`。扫描 result `{session_id}`；实验动作 result `{experiment}`。
- `GET /api/sessions` → SessionSummary 数组。
- `GET /api/sessions/:id` → `{session,evidence,summary,insights}`。session/Observation 沿用现有模型；insights 数组 `{level:'info'|'warning'|'success',title,detail,evidence_ids}`。
- `GET /api/sessions/:id/report` → Markdown 下载。
- `POST /api/baseline`，body `{session_id}` → `{baseline_id}`。
- `GET /api/compare?before=:id&after=:id` → `{before_id,after_id,compatible,notes,changes:[{subject_id,probe_id,field,before,after}],request_changes:[{subject_id,target,before,after}]}`。比较仅对共同设备、同一探针/目标，避免把时间或 PID 漂移当故障。
- `GET /api/labs` → 实验数组。
- `POST /api/labs`，body `{scenario_id:'proxy_route'|'upstream_failure'}` → Job。
- `GET /api/labs/:id` → Experiment。
- `POST /api/labs/:id/investigate`，body `{}` → Job。
- `POST /api/labs/:id/repair`，body `{}` → Job。
- `GET /api/labs/:id/report` → 实验 Markdown 下载。

SessionSummary：`id,case_id,objective,started_at,status,subjects,subject_count,evidence_count,request_count,passed_requests,failed_requests,duration_ms,probe_status_counts`。

Experiment：`id,scenario_id,title,phase ('faulty'|'diagnosed'|'restored'|'interrupted'),created_at,subject_id,endpoint,runnable,baseline,observations,steps,hypotheses,diagnosis,verification`。
steps：`{id,title,detail,status,evidence_ids}`。diagnosis：`{title,confidence,reason,evidence_ids,action_id,action_label}` 或 null。verification：`{success,before_evidence_id,after_evidence_id}` 或 null。hypotheses：`{id,title,status,evidence_ids}`。scenarios：`{id,title,description,symptom}`。

## 核心交互

1. 总览显示真实最近快照；开始诊断产生 job，完成后刷新数据并可打开详情。无快照时展示开始诊断入口。
2. 设备页呈现配置中的设备和能力；连接设置能编辑实际 HTTP URL、Mihomo controller/socket、SSH alias，并新增/移除目标与设备。未实现原生采集的平台不伪装成可运行。
3. 历史列表可搜索、筛选、打开证据详情、下载报告；采集完整的快照可设为基线，与后续快照进行字段与请求结果对比。
4. 实验室提供两种故障。创建实验执行真实 baseline 与故障请求；开始调查依据观测选择后续探针；修复并复测修改所属 fixture、再次请求原目标；显示前后证据并可导出报告。新建实验会结束之前未完成的隔离服务，UI 应提示。
5. 请求加载/错误/无数据均有明确可操作状态；操作按钮在任务执行时禁用，刷新后能从 bootstrap.jobs 恢复任务状态。没有纯装饰按钮。

## 验收

本机从 UI 实跑真实快照、历史与对比；两种模拟故障分别完成故障请求、不同调查分支、修复及相同目标复测；桌面与窄屏浏览器检查；安装包启动及离线静态资源检查。原有 CLI 和第一阶段验证保持有效。
