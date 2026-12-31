# macOS 应用

双击打开，输入一句话就能出稿。应用自带本机助手服务，不需要在终端里启动。用户的 Mac 需要 Apple 芯片、macOS 15 或更新，以及已登录的 Codex 或反重力，不需要 Python、Homebrew、Blood 和本仓库。

## 文件对话框

增强版使用系统打开与保存面板。可直接导入项目、单块画板、图片和批注，也能把项目、画板 JSON、当前画板 SVG 和离线 HTML 保存到自选位置。普通文本复制保留系统剪贴板行为。

## 指针和捏合

`Pointer.m` 按编辑器说的形状换指针，并把触控板的捏合转成带 Command 的精确滚动，由画布围绕指针缩放。Blood 的宿主本身没有这两样。

## 构建和测试

在仓库根目录运行以下命令。需要 macOS、Xcode 命令行工具、Python 3、Blood 0.0.26 和 FastBlood。构建脚本优先查找 `~/.blood/bin` 与相邻的 `../fastblood/bin`。

```sh
export PATH="$HOME/.blood/bin:$PWD/../fastblood/bin:$PATH"
fastblood check
platform/macos/test.sh
python3 -B platform/macos/build.py
open build/macos/BloodCanvas.app
```

构建脚本先在临时工作区运行 `fastblood build`，再把生成的宿主复制到临时 `vendor` 目录，接入原生服务后重新编译。补丁要求精确匹配 FastBlood 的宿主声明，若上游接口变化会中止并给出不匹配的位置。仓库的 `.fastblood` 和 `build/desktop` 保持原样。产物经过本地临时签名，未公证。签名始终打开强化运行时，和公证后的限制一致。

增强版和普通版使用相同的应用标识与默认存稿目录。为避免两份应用同时写入同一存稿，可用独立测试目录启动增强版。

```sh
FASTBLOOD_DATA="$(mktemp -d)" build/macos/BloodCanvas.app/Contents/MacOS/app
```

`test.sh` 同时运行六部分：原生读写和颜色样本、指针和捏合（窗口不显示）、自带服务、安装包检查、内置运行时，以及用临时宿主验证 Blood 与原生代码的调用约定、中文数据往返、协议前缀去除及取消与错误分支。最后一部分读取 `fastblood check` 生成的框架目录，在临时副本中用测试路径替代交互面板，不打开窗口。面板本身可手动验收，选择一张透明 PNG 导入，另存画板 JSON 后重新打开，最后保存 HTML 并在浏览器检查交互。取消任一面板时应保留原稿。

用 `--out 目录 --id com.example.trial` 可生成另一份标识和数据都独立的应用。

## 自带的本机服务

构建时把 `tools/mcp`、`tools/canvas`、`library`、编译好的校验程序和一份 Python 放进 `Contents/Resources/server`。`Server.m` 负责启停，`serve.py` 是服务入口。

| 情况 | 行为 |
|---|---|
| 端口 | 优先 47831，被占用时另选空闲端口，并告诉编辑器 |
| 工作目录 | 应用数据目录里的 `workspace`，日志是同处的 `server.log` |
| 两个窗口 | 数据目录相同就共用一个服务，最后一个窗口退出后才停止 |
| 退出或崩溃 | 窗口持有的管道由系统关闭，服务随即停止自己和正在运行的助手 |
| 服务意外退出 | 约一秒后在原端口重启，连续三次失败后每 30 秒再试 |
| 没有能用的助手，例如没装、没登录，或 npm 装的 Codex 缺 Node.js | 开始页说明原因和下一步，解决后自动接上 |
| 应用里的 Python 缺失或损坏 | 开始页请用户重新下载安装，已画内容不受影响 |

从访达启动的应用拿不到终端的 `PATH`。`serve.py` 启动时在后台问一次登录 shell（`$SHELL -ilc`，最多 5 秒），问不到时改问 `launchctl getenv PATH`，再补上 Homebrew、`~/.local/bin`、`~/.opencode/bin`、npm、pnpm、nvm、volta 等常见位置。问 shell 时禁止运行苹果的占位程序，所以启动文件里的 `git` 等不会弹出安装窗口。卡住的 shell 会被停掉。应用只用自带的 Python。构建时没有带上的开发版才去找这台 Mac 上的 Python 3.9 或更新版本。调试时可用环境变量 `BLOODCANVAS_PYTHON` 指定另一个。启动参数带有 `--canvas-bridge=端口` 时不启动自带服务，而是连接你自己运行的那一个。例如 Codex 插件的候选稿写在它自己的项目目录里，要用这种方式查看。

## 自带的 Python

试用者的 Mac 可能没有 Python，系统的 `/usr/bin/python3` 在没装命令行工具时只会弹出安装窗口，所以应用自带一份。

| 项目 | 内容 |
|---|---|
| 来源 | [python-build-standalone](https://github.com/astral-sh/python-build-standalone) 20260504 版的 CPython 3.12.13，arm64，只依赖系统库，支持 macOS 11 起 |
| 构建时从哪里取 | `~/.local/share/uv/python/cpython-3.12.13-macos-aarch64-none`，即 `uv python install 3.12.13` 的位置。放在别处时用 `BLOODCANVAS_PYTHON_HOME` 指定 |
| 大小 | 约 26 MB，压缩后约 11 MB。已去掉测试、窗口库、安装工具和调试符号 |
| 许可证 | Python 用 PSF 许可证；内含 OpenSSL、libffi、mpdecimal、liblzma、bzip2、Expat 和 SQLite，均允许随应用分发。全文在 [licenses/python.txt](../../licenses/python.txt)，构建时放进应用 |

找不到它时仍能构建开发版，但 `package.py` 会拒绝打包。

## 内置运行时

没有装 Codex 或反重力的人，填入自己的密钥就能用它画图。约定见[内置运行时](../../docs/v1-builtin.md)。

| 项目 | 内容 |
|---|---|
| 来源 | [Pi 1.12.0](https://github.com/earendil-works/pi/releases/tag/v1.12.0) 官方 arm64 程序，构建时核对 SHA-256，支持 macOS 13 起 |
| 缓存 | 第一次构建时下载到 `~/Library/Caches/bloodcanvas`，可用 `BLOODCANVAS_CACHE` 换地方。没有网络也没有缓存时会说明缺什么，开发版照常生成，`package.py` 拒绝打包 |
| 位置 | `Contents/Resources/runtime/pi`。`serve.py` 用 `BC_RUNTIME` 给出完整路径 |
| 留下的文件 | `pi`、`package.json`、`photon_rs_bg.wasm`（缩小图片，没有它图片会被悄悄丢掉）。主题、文档、示例，以及只给终端界面读剪贴板的 `.node` 都不带 |
| 权限 | 强化运行时，没有任何权限声明。它因此不用 JIT：文字回答一样快，但超过 2000 像素的图片要缩小二十秒左右，交给它之前应先缩小 |
| 许可证 | Pi 用 MIT。程序里还有 Bun 和一百多个包，其中 JavaScriptCore 用 LGPL 2、TinyCC 用 LGPL 2.1。全文在 [licenses/pi.txt](../../licenses/pi.txt)，由 `notices.py` 收集，换版本时重新运行 |

`test_runtime.py` 用一个假的模型服务检查它能回答、不带工具、不碰 `~/.pi`。加上应用的路径，就检查那一份。

Intel 版本还没有做，需要：`pi-darwin-x64.tar.gz`（SHA-256 `9f80ba641a765dbc97279397f41b635e0a2888094fca70031c132852756e6bcb`）、x86_64 的 Python 3.12.13、为 x86_64 编译的应用和校验程序，以及把 `Info.plist` 与 `package.py` 里的 arm64 换掉。还要确认 Blood 能为 x86_64 构建，并在一台 Intel Mac 上试过。

## 给试用者的安装包

```sh
python3 -B platform/macos/build.py
python3 -B platform/macos/package.py
```

`build/macos` 里会得到 `BloodCanvas-版本-构建号-arm64.dmg` 和同名 `.json`（大小、SHA-256、系统要求）。构建号是提交数，请先提交再打包。镜像里有应用、应用程序文件夹的替身和[使用说明](trial.html)。

打包前会检查应用里的每个程序：只链接系统库，只含 arm64，不要求比 `Info.plist` 更新的 macOS，文件里没有这台 Mac 的个人目录。任何一项不符就停下。

想在这台 Mac 上模拟没有开发工具的环境，把应用从镜像复制到仓库以外，再用 `bare.sh` 启动。它换用独立的个人目录和系统自带的 `PATH`，并禁止访问 Homebrew、Blood、Python、Xcode 和本仓库。这不等于在另一台 Mac 上试过。

```sh
platform/macos/bare.sh /tmp/try/home /tmp/try/BloodCanvas.app/Contents/MacOS/app
```

新 Mac 上的 `git`、`python3`、`xcrun` 等只是占位程序，一调用就弹出安装开发工具的窗口。`bare.sh` 会拦住它们，不弹窗，并把按名字调用的记到个人目录的 `stubs.log`，这个文件应当不存在。在这里问不到登录 shell，因为系统不允许再套一层限制，所以助手要放在常见位置，例如 `~/.local/bin`。

## 公证

没有公证时，每位试用者第一次都要在「系统设置 → 隐私与安全性」里放行这一个应用。不要让人关闭整台 Mac 的保护。

需要账号所有者亲自做：

1. 加入 [Apple Developer Program](https://developer.apple.com/programs/)，需付年费。
2. 在 Xcode → Settings → Accounts 登录，在 Manage Certificates 里新建 Developer ID Application 证书。
3. 在 account.apple.com 生成一个 App 专用密码。
4. 在自己的终端里运行下面这行，按提示输入密码。密码只存进钥匙串，不要写进文件或对话。

```sh
xcrun notarytool store-credentials bloodcanvas --apple-id 你的账号 --team-id 你的团队编号
```

之后每次发布运行：

```sh
ID="Developer ID Application: 名称 (团队编号)"
python3 -B platform/macos/build.py --sign "$ID"
python3 -B platform/macos/package.py
DMG=$(ls -t build/macos/*.dmg | head -1)
codesign --sign "$ID" --timestamp "$DMG"
xcrun notarytool submit "$DMG" --keychain-profile bloodcanvas --wait
xcrun stapler staple "$DMG"
spctl --assess --type open --context context:primary-signature --verbose "$DMG"
shasum -a 256 "$DMG"
```

最后两步会改变文件，以最后一行的校验值为准。没通过时用 `xcrun notarytool log 编号 --keychain-profile bloodcanvas` 看原因。公证通过后，把使用说明里「第一次打开」一节改掉。

不需要权限声明文件（entitlements）：应用、校验程序、自带的 Python 和内置运行时都在强化运行时下运行过，没有动态生成代码，也不加载别人签名的库。这些命令尚未用真实证书运行过。

## 接入约定

只有接入文件服务的宿主会在 `runtime.Model.open` 的参数中追加 `--canvas-files`。所有读写仍由应用发出 `fx` 请求并通过 `Msg.Device` 处理结果。宿主只读取用户所选的单一常规文件，且不把路径传回应用。系统保存面板负责确认覆盖，写入使用原子替换。

| 请求 | 行为 |
|---|---|
| `fx.asset("bc-import/project")`、`fx.asset("bc-import/board")` | 读取最多 16 MiB 的 JSON 或文本 |
| `fx.asset("bc-import/reviews")` | 读取最多 1 MiB 的批注文件 |
| `fx.asset("bc-now")` | 立即返回当前毫秒时间与时区分钟数，如 `1767100000000 480`，供改动记录使用 |
| `fx.asset("bc-import/image")` | 读取最多 64 MiB 的 PNG、JPEG 或 WebP，返回图片传输 JSON |
| `fx.asset("bc-import/clip")` | 剪贴板里有一张图片，或一个 PNG、JPEG、WebP 文件时，返回同样的图片传输 JSON；没有时返回 `.Missing`，不弹窗 |
| `fx.clip` 内容以 `bc-save/project`、`bc-save/board` 或 `bc-save/svg` 和换行开头 | 只保存换行之后的 UTF-8 内容 |
| `fx.clip` 内容以 `<!doctype html>` 开头 | 以 `bc-save/html` 名义原样保存完整 HTML。默认文件名取第一个标签里的 `data-file`，没有时用 `prototype.html` |

成功时返回同名 `fast.Answer.Asset`。导入包含文件数据，保存返回空字节数组。用户取消返回 `.No` 与 `.Missing`，失败返回 `.No` 与 `.Failed`。

图片协议与[文件助手](../../tools/transfer.md)一致。ImageIO 读取第一帧并按 EXIF 方向转正，默认最长边 8192 像素。若内嵌 PNG 和预览超过 8 MiB，逐次将最长边减半，最小尝试 512 像素。预览记录 33 × 33 个按行排列的非预乘 RGBA 采样点。较大的图片会在对话框关闭后同步处理，可能出现短暂停顿。
