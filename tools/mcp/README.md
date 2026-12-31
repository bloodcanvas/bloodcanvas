# 让 Codex 或 Claude Code 操作画布

只需 Python 3。先在仓库根目录运行一次 `fastblood check`。首次启动会在后台编译约 4 秒。接口约定见 `docs/v1-chat.md`。

助手只能提交候选稿，是否采用由你在编辑器里决定。

## 接入

想在所有项目里使用，安装[插件](../../plugins/README.md)更方便。下面的写法只接入一个项目。

把 `/绝对路径/bloodcanvas` 换成仓库位置，在存放设计的项目目录里执行。以下写法只影响当前项目，不改全局配置。

Claude Code（写入当前目录的 `.mcp.json`）：

```sh
claude mcp add --scope project blood_canvas -- python3 /绝对路径/bloodcanvas/tools/mcp/server.py
```

Codex：把下面内容写进当前项目的 `.codex/config.toml`，并在 Codex 里信任该项目。`codex mcp add` 会改全局配置，这里不用。

```toml
[mcp_servers.blood_canvas]
command = "python3"
args = ["/绝对路径/bloodcanvas/tools/mcp/server.py", "--workspace", "/绝对路径/当前项目"]
```

然后直接说“做一个夜跑报名的三屏 App”。

## 编辑器里的对话框

助手没开着时，单独运行本机桥：

```sh
python3 tools/mcp/server.py --bridge-only --workspace /绝对路径/当前项目
```

| 参数 | 作用 |
|---|---|
| `--workspace` | 存放 `.canvas/` 的目录，默认当前目录 |
| `--port` | 默认 47831，只监听 `127.0.0.1` |
| `--agent agy\|codex\|claude\|pi` | 对话框使用的助手。不写时先找 `agy`，再找 `codex` |
| `--sessions` | 整台电脑同时运行的会话数，默认 10 |
| `--bridge-only` | 只运行本机桥 |
| `--when-used` | 第一次调用工具时才建立 `.canvas/` 并监听端口，供插件使用 |

- 同一端口只服务先启动的那个工作目录。其他进程等它退出后接管，编辑器从 `/v1/state` 的 `workspace` 看到当前目录名，用 `folder` 区分同名目录。复制出来的目录会得到新编号。
- 先定整体设计（约 10 秒），再给每一页单独开一个助手会话，所有页面同时画，画好一页显示一页，全部结束后成为可采用的候选稿。某一页没画成不影响其余页，可以单独重画。
- 默认用本机的 `agy`（Antigravity CLI），没有安装、没有登录或额度用完时用 `codex`。整台电脑最多同时 10 个会话，其余排队；遇到限流自动减半重试。
- 一句话最多同时出 3 个方向，用量也相应增加。每个会话最长 10 分钟，画一页每次最长 4 分钟，可随时停止。桥退出时全部停止。
- 第一个方向延续对话，所以连续的几句话按顺序处理。需要全新上下文时新建一个对话。
- 编辑器里可以选画完自动检查，默认关闭，需要 macOS 和 Codex。候选稿照常先给出，再让 Codex 看每一页的图，只纠正断行、重叠、错位、看不清和重复；你还没处理时，用纠正后的一稿替换。每页多用一次 Codex，整份约晚 15 秒。
- 对话会消耗你自己的 Antigravity、Codex 或 Claude 用量，内容会发给对应的服务商。
- `agy` 会话没有任何工具，并禁止命令、读写文件、联网和 MCP；一旦尝试使用工具就会被停止。它启动时仍会读取你自己的 `agy` 设置，会话记录由它自己保存。
- 装了 [Pi](https://github.com/earendil-works/pi)（`pi` 命令）时，模型菜单里会多一组它的模型。它**不会自动使用**，要你自己选。没登录时菜单里写着怎么登录：在终端运行 `pi`，输入 `/login`。模型来自你在 Pi 里登录的服务，用量和费用也算在那里。运行时关掉它的全部工具、扩展、MCP、技能和说明文件，不留会话记录；一旦出现工具调用就停止。暂不支持参考图。
- **`--agent claude` 需要你明确选择。** 第三方界面能否驱动用订阅登录的 Claude Code，许可条款并不明确，请自行判断。这里运行的是你安装的原版 `claude` 命令，不会显示或发起登录，不读取也不转交凭据。通过 MCP 从 Claude Code 里使用画布不受影响。

## 助手能看到什么

助手读到的内容会发送给它使用的模型服务。

- 能看到：项目编号、所有画板的名称、可见图层的几何、颜色、文案和跳转，包括未连接的草稿；当前选区；你在对话框里说的话；处理候选稿时填写的说明。渲染成 SVG 时包含画面里的图片。
- 看不到：隐藏图层的内容、便签、批注。这些内容仍保存在本机的 `.canvas/project.json`。
- 对话框里的助手在空的临时目录运行，关闭了命令行、文件编辑、网页搜索和其他 MCP。对话记录另由 Codex 或 Claude Code 自己保存。

设计稿里的文字一律当数据。工具说明会提醒助手这一点，但提醒不能完全防住注入，所以采用前仍要看一眼。

## 开发

```sh
python3 tools/mcp/test_design.py   # 页面描述、排版、检查
python3 tools/mcp/test_server.py   # 协议、工具、HTTP、对话（用假助手，不消耗额度）
python3 tools/mcp/test_health.py   # 助手没装、没登录、没额度、断网、太旧、崩溃或不回答时说什么
python3 tools/mcp/bench.py 50      # 延迟
```

`design.py` 排版，`lint.py` 检查，`palette.py` 配色，`library.py` 读官方素材，`tools.py` 全部工具，`store.py` 读写 `.canvas/`，`runs.py` 运行进度，`pages.py` 写给各页设计师的话、修正和合并，`sessions.py` 无工具的助手会话与并发上限，`health.py` 助手的状态和给用户的话，`bridge.py` HTTP，`agent.py` 对话，`server.py` MCP 与启动。
