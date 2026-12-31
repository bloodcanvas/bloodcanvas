# 内置运行时

没有装 Codex 或反重力的人，填入一家模型服务的密钥就能出图。应用自带运行时，不用终端，不用另装程序。菜单里叫“内置”，不写运行时的名字，以后可以换。

## 选型

2026-12-31 下载官方程序，用本机的模拟模型服务各跑了一次，没有连真实模型。

| | Pi 1.12.0 | goose-acp 1.64.0 |
|---|---|---|
| 许可 | MIT | Apache-2.0 |
| 下载 / 解开 | 46 MB / 104 MB | 8 MB / 16 MB |
| 从启动到开始回答 | 0.3 秒，刚签名后第一次 1.1–1.3 秒 | 0.2–0.4 秒 |
| 内存 | 约 105 MB | 约 175 MB |
| 交给模型的工具 | 0 个 | 默认 10 个，含运行命令和写文件；用配置关掉后还剩 1 个 |
| 模型硬要用工具 | 没有执行 | 默认会请求许可；关掉后没有执行 |
| 提示词 | 换成我们的，另加模型名和文件夹 | 保留它自己的一段（1595 字符） |
| 读文件夹里的 AGENTS.md | 不读 | 默认会读，可以关 |
| 留下的文件 | 三个小配置文件 | 会话数据库和模型目录 |

结论：用 Pi。goose-acp 要同时做到零工具、只用我们的提示词、不留会话，才再考虑。真实模型的速度和质量还没有比过，需要用户的密钥。

## 分工

- **打包**（`platform/macos`）：把 Pi 放进应用的 `Contents/Resources/runtime/`，只留运行需要的文件，按固定的版本和 SHA-256 核对，用应用的签名重新签，带上许可文件。环境变量 `BC_RUNTIME` 给出程序的完整路径；在应用里由 `serve.py` 自己一开始填上，服务读过就从环境里去掉。
- **本机服务**（`tools/mcp`）：助手 `builtin`，只用 `BC_RUNTIME` 那一份，从不去找用户自己的 Pi。
- **界面**（`app`）：菜单里的“内置”和填密钥的表单。

## 规则

- 启动参数与 `PI_ALONE` 相同。出现任何工具事件就停止。
- 它有自己的文件夹（`PI_CODING_AGENT_DIR` 在应用数据里），不读不写 `~/.pi`，也不继承用户环境里的任何模型密钥。
- “自动”先选已就绪的反重力和 Codex。两个都没装、没登录、太旧或打不开，而内置已经填好密钥时，才用内置。
- 用自己的密钥会花钱，所以不悄悄改用它：别的助手额度用完、连不上，或刚刚被它的服务拒绝时，自动不接替，只说可以在菜单里选内置；别的助手画到一半失败后点“重试”，也不会换成内置。应用刚启动、还没找完本机程序时，同样不接替。
- 密钥只经过应用的密码框、系统钥匙串和本机服务的内存。不写进项目、状态、日志、命令行参数、错误信息，也不从接口返回。
- 只有用户按下“保存”才联网检查密钥，只发给所选的那一家。

## 接口

`/v1/state` 的助手列表总有一项 `builtin`；没有 `BC_RUNTIME` 或不是桌面应用启动的服务，没有这一项，也没有下面的 `builtin` 字段。没填密钥时状态是 `key`，`why` 是“未填密钥”，`fix` 总是空串。余额或额度用完时是 `limited`，程序坏了是 `broken`。`models` 是所选服务的模型，编号带服务名，如 `deepseek/deepseek-flash`；通义千问的模型没有级别。另带：

```json
{"builtin":{"services":[{"id":"deepseek","name":"DeepSeek","page":"https://platform.deepseek.com/api_keys"}],"service":"","ready":false,"checking":false,"failed":"","say":""}}
```

`POST /v1/key`，只接受桌面应用启动的服务，请求检查与其他 `/v1` 接口相同：

| 内容 | 作用 |
|---|---|
| `{"do":"set","service":"deepseek","key":"…","check":true}` | 填入并检查。应用启动时重新交一次，`check` 为 `false` |
| `{"do":"forget"}` | 忘掉密钥，停下用它的工作 |

回答只有 `{"ok":true}`，结果看 `/v1/state`。内容不对是 400；不是桌面应用启动的服务，回答 `{"ok":false,"error":"请在 Blood Canvas 应用里填写"}`。密钥是一行可见的 ASCII 字符，不含空格、双引号和反斜杠，最多 512 个，应用先去掉首尾空白。

- `check` 为 `true`：`checking` 变成 `true`，查完变回 `false`。通过了才换上新密钥。没通过时 `failed` 和 `say` 说明原因，**原来的服务和密钥照旧能用**，所以 `ready` 为 `true` 时也可能有 `failed`。应用只在 `checking` 为 `false`、`failed` 为空、`service` 是所选的那家时，才把新密钥存进钥匙串。
- `check` 为 `false`：马上就绪，不联网。
- 画图时服务不再接受密钥：`ready` 变成 `false`，`failed` 是 `refused`，助手状态回到 `key`。应用不要因此删掉钥匙串里的密钥，服务偶尔会误拒，下次启动再试一次。

`failed` 有：`refused` 密钥不对，`funds` 余额不足，`region` 所在地区不能用，`offline` 断网，`service` 服务没回应。

`POST /v1/guide` 加一种内容 `{"service":"deepseek"}`，在浏览器打开这家服务获取密钥的页面，只认列表里的服务。打不开时，应用把网址放进剪贴板。

## 服务

2026-12-31 按各家官方文档填写，写在 `tools/mcp/runtime.py`。只用按量计费的正式接口；编程套餐的条款常限定用途，不用。第一个模型是默认的。

| 服务 | 接口 | 检查密钥（不花钱） | 模型 |
|---|---|---|---|
| DeepSeek | `api.deepseek.com` | 余额 | V4.1 Flash、V4 Pro |
| Kimi | `api.moonshot.cn/v1` | 余额 | K3.1 Pro、K3.1 Pro Highspeed |
| 通义千问 | `dashscope.aliyuncs.com/compatible-mode/v1` | 模型列表，文档没写，实测存在 | Qwen4 Max、Qwen3.7 Plus、Qwen3.8 Flash |
| 智谱 | `open.bigmodel.cn/api/paas/v4` | 模型列表，文档没写；错的密钥一律 401，所以 404 也算通过 | GLM-5.4、GLM-5.3 Flash |
| MiniMax | `api.minimax.cn/anthropic` | 模型列表 | M4、M4 Highspeed、M3.1 Flash |
| OpenAI | `api.openai.com/v1` | 模型列表；只许问模型的密钥也算通过 | GPT-6.2 Sol、GPT-6.1 Terra、GPT-6.3 Astra |
| Gemini | `generativelanguage.googleapis.com/v1beta` | 模型列表 | 4 Neon、4 Hydrogen |
| OpenRouter | `openrouter.ai/api/v1` | 密钥自己的额度，看不到账户余额 | GLM-5.4、DeepSeek V4.1 Flash、Kimi K3.1 Pro |

- 运行时自带的通义千问和智谱只有编程套餐，所以这两家的地址和模型写在我们自己的 `models.json` 里。那个文件只有环境变量的名字，没有密钥。
- 能查到余额的只有 DeepSeek 和 Kimi。其他几家余额不足，要到画图时才知道。
- 通义千问不先思考就回答，其他默认用最低的级别。
- 一次回答最多 65536 个 token。运行时原来会要到一百万，有的服务按这个数预扣余额或计入限额。
- 运行时和检查密钥用的 `curl` 只得到一份写明的环境：语言、临时文件夹、证书和代理，也包括系统设置里的代理。
- 写得慢的页面：到了时限，只要最近 30 秒还在写就继续，最多两倍时间。用户自己的 Pi 也一样。
- 2026-12-31 用真的 Pi 1.12.0 和模拟服务试过每一个模型：地址、级别、请求里没有工具、错误的说法、留下的文件里没有密钥。用假密钥问过八家真的服务，都答“密钥不对”。没有用真密钥画过图，速度和质量还不知道。

## 界面怎么用这些接口

代码在 `app/key.blood`，测试在 `app/key_tests.blood`。

- 检查通过后才把密钥交给 `fx.keep`，名字是 `builtin-` 加服务的 id。`State` 只记是哪一家（`key_service`）。
- 每次连上本机服务，`service` 和 `failed` 都为空、`ready` 和 `checking` 都为假时，应用把密钥交一次，`check` 为 `false`。从没填过密钥的人不会触发钥匙串。
- 换密钥时旧的留着，新的检查通过才替换。新的不行时，本机服务继续用旧的，应用只说新的哪里不对。
- 移除要按两次，因为很多服务只显示一次密钥。
- **macOS 还不能保存**：FastBlood 0.2.0 的 `fx.keep` 只接了 Linux 的 libsecret，在 macOS 上回答 `Unsupported`。补上之前，密钥用到应用关闭为止，表单会这样写。
