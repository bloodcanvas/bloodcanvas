# 在应用里安装和登录 Codex

没有 Codex 的人不用打开终端：按一次按钮安装，再按一次登录。代码在 `tools/mcp/setup.py`，测试在 `test_setup.py`；界面在 `app/setup.blood`，开始页和模型菜单共用。

## 官方怎么说

2026-12-31 查到的，当时的版本是 0.180.0。

| 事实 | 来源 |
|---|---|
| 不需要 Node.js 或 Homebrew：官方安装脚本下载 `codex-package-<aarch64 或 x86_64>-apple-darwin.tar.gz` | [README](https://github.com/openai/codex#installing-and-running-codex-cli)、[install.sh](https://github.com/openai/codex/blob/main/scripts/install/install.sh) |
| 下载源是 `releases.openai.com/codex`，目录 `/channels/latest` 里有版本和每个文件的 SHA-256 | [目录](https://releases.openai.com/codex/channels/latest) |
| Apple 芯片 178 MB，Intel 192 MB，解开后约 370 MB | [0.180.0 版](https://github.com/openai/codex/releases/tag/rust-v0.180.0) |
| 需要 macOS 12 或更新 | [安装说明](https://github.com/openai/codex/blob/main/docs/install.md) |
| Apache 2.0 许可 | [LICENSE](https://github.com/openai/codex/blob/main/LICENSE) |
| 登录用 `codex login`，在浏览器里完成 | [登录说明](https://developers.openai.com/codex/auth) |
| `codex login` 一开始就会**退出并作废已有的登录** | [login.rs](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/cli/src/login.rs) 的 `clear_existing_auth_before_login` |
| 登录时在本机 1455 端口等浏览器回来，被占用就用 1457 | [server.rs](https://github.com/openai/codex/blob/main/codex-rs/login/src/server.rs) |

签名是 `Developer ID Application: OpenAI OpCo, LLC (2DC432GLL2)`。这是在 npm 装的 0.180.0 上看到的，下载包本身还没有实际下载核对过。

我们不运行官方的安装脚本：它会改终端的启动文件，并在 `~/.local/bin` 放一个链接。

## 安装

1. 用户按下按钮才开始，之前不联网。按钮旁写明来源和大小。
2. 看系统版本和剩余空间（至少 900 MB）。
3. 用系统自带的 `curl` 下载，只走 https。它认得这台 Mac 的证书；系统设置里的代理也会用上。断了自动续传，最多再试 4 次。
4. 核对 SHA-256，只解出普通文件，再逐个核对程序的苹果签名是不是 OpenAI 的。全部通过后才第一次运行。
5. 放进应用数据文件夹的 `codex/<版本>/`，由 `codex/current` 指向它。

不用管理员权限，不改终端设置，也不动用户已有的 Codex。用户自己的那份能打开时总是先用它；打不开时才先用我们这份。

- **取消**：停下并删掉下载的部分。因为断网或关掉应用而中断的，下次接着下。
- **更新**：再安装一次，就换成最新版。目前没有自动更新。
- **移除**：`remove` 只删应用自己的那份。登录属于用户的 Codex 设置，会留着。

## 登录

- 先问 `codex login status`。只有它明确回答“Not logged in”，才运行 `codex login`。已经登录或看不出来时都不运行，免得把人退出登录。
- 浏览器由 Codex 自己打开。应用只等它结束，最多 10 分钟。
- 登录地址在 Codex 的输出里，所以输出只用来判断失败原因，不保存、不显示、不写日志。
- 应用不读凭据文件，也从不退出登录。

## 接口

`POST /v1/setup`，内容是 `{"do":"install"}`，也可以是 `login`、`cancel`、`remove`。别的词一律拒绝，同时只做一件事。只有桌面应用启动的服务接受它，请求检查和其他 `/v1` 接口相同。

`/v1/state` 多带 `setup`：

```json
{"setup":{"have":"","doing":"install","phase":"download","got":52428800,"size":177929905,"failed":"","say":"正在下载 Codex。","step":"","source":"releases.openai.com","mb":178}}
```

| 字段 | 意思 |
|---|---|
| `have` | `own` 用户自己的，`ours` 应用装的，空是没有 |
| `doing` | `install`、`login`，空是没有在做 |
| `phase` | `download`、`check`、`unpack`、`browser` |
| `got`、`size` | 已下载和总共的字节数 |
| `mb` | 下载前显示的大约大小 |
| `failed` | 失败的原因，空是没有失败 |
| `say`、`step` | 给用户看的一句话和下一步 |

`failed` 有：`offline` 断网，`blocked` 网络不允许，`service` 下载服务没回应，`space` 空间不够，`folder` 不能写入，`macos` 系统太旧，`damaged` 文件不完整，`untrusted` 签名不对，`dead` 装好了打不开，`port` 端口被占，`company` 公司设置不允许，`closed` 登录没有完成，`unsure` 看不出有没有登录。 一旦 Codex 能用了，旧的失败就清掉，以后不会再出现。

登录页面被关掉时，Codex 不会告诉我们，只能等用户取消或 10 分钟到时。所以等待时一直有“取消”。
