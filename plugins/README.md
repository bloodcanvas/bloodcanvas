# 在 Codex 和 Claude Code 里设计

装好插件后，在任意项目文件夹里打开对话，直接说“做一个夜跑报名的三屏 App”。助手提交候选稿，你在 Blood Canvas 编辑器里决定是否采用。

## 准备

- Python 3.9 或更新版本。
- [Blood](https://blood-lang.org) 0.0.26。插件用它校验设计稿，第一次使用时编译几秒。没有它时助手会说明缺什么。

在本仓库根目录打包：

```sh
fastblood check
python3 plugins/pack.py
```

结果在 `build/plugins`。安装后请保留这个目录，Claude Code 直接从这里运行。

## 安装

以下命令会修改你自己的 Codex 或 Claude Code 配置。

| | 安装 | 移除 |
|---|---|---|
| Codex | `codex plugin marketplace add "$PWD/build/plugins"`<br>`codex plugin add blood-canvas@blood-canvas` | `codex plugin remove blood-canvas@blood-canvas`<br>`codex plugin marketplace remove blood-canvas` |
| Claude Code | `claude plugin marketplace add "$PWD/build/plugins"`<br>`claude plugin install blood-canvas@blood-canvas` | `claude plugin uninstall blood-canvas@blood-canvas`<br>`claude plugin marketplace remove blood-canvas` |

安装后新开一个对话。只想在 Claude Code 里试一次、不改配置：`claude --plugin-dir build/plugins/blood-canvas`。

更新：重新运行 `pack.py`。Codex 用的是副本，要再执行一次 `codex plugin add blood-canvas@blood-canvas`。然后新开对话。

## 数据放在哪里

- 设计数据在当前项目的 `.canvas/`，第一次用到画布工具时才建立，默认不会提交到 Git。移除插件不会删除它，不需要时自己删。
- 用户主目录和磁盘根目录不算项目，插件会拒绝在那里建立数据。
- 编辑器通过 `127.0.0.1:47831` 读取候选稿。两个项目同时使用时，编辑器只连先开始的那个。
- 助手读到的设计内容会发送给它使用的模型服务，范围见 [tools/mcp/README.md](../tools/mcp/README.md)。

## 目录

| 路径 | 内容 |
|---|---|
| `blood-canvas/skills/design-screens/` | 两边共用的设计步骤 |
| `blood-canvas/.claude-plugin/`、`.codex-plugin/` | 各自的清单和 MCP 启动方式 |
| `.claude-plugin/`、`.agents/plugins/` | 各自的本地插件目录 |
| `pack.py` | 把服务和校验源码装进插件，两边都只认插件内的文件 |

Codex 不会告诉插件的 MCP 服务自己装在哪里，所以它的启动命令在 `$CODEX_HOME/plugins/cache/` 里查找，工作目录则由 Codex 设为当前项目。这一点在 codex-cli 0.172.0 上验证过，升级后请重跑测试。

```sh
claude plugin validate --strict plugins/blood-canvas
claude plugin validate --strict plugins
python3 plugins/test_plugins.py
```

没有验证：Windows、Linux，以及两边的桌面应用。没有发布到任何插件市场；发布前还要确定许可证。
