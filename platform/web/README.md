# Blood Canvas Web 文件适配

在仓库根目录准备 Blood 0.0.26、FastBlood、Python 3 和带 `wasm-ld` 的 LLVM，按以下命令构建。

```sh
export PATH="$HOME/.blood/bin:$PWD/../fastblood/bin:$PATH"
platform/web/build.sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory build/web
```

打开 [本机 Web 编辑器](http://127.0.0.1:8000/)。如果之前已经执行过 `fastblood build web`，可只运行 `platform/web/build.sh --install`。重复安装结果相同。每次直接重新构建 Web 后都要重新安装适配器。部署只需拷贝生成的 `build/web` 目录，用支持 `application/wasm` 的 HTTP 服务器提供文件。

安装脚本读取 FastBlood 生成的原始宿主，核对两个插入点，扩展 `build/web/window.js`，并在 `build/web/host.js` 加一行。它把 [文件助手](../../tools/transfer.html) 的 PNG 转换代码和 [浏览器适配器](adapter.js) 嵌入同一模块。遇到宿主版本或已有修改不匹配，安装会停止，原文件保持不变。`.fastblood` 目录始终只读。

## 使用

- 打开「插入 → 选择图片文件」，选择 PNG、JPEG 或 WebP。浏览器按原始比例缩小到最长边不超过 8192 像素，转换为 PNG，并附带 33 × 33 的 RGBA 预览。限额含 Base64 和预览。若超过 8 MiB，可先用[离线助手](../../tools/transfer.md)缩小检查，或换较小的原图。
- 在「交付」中通过「打开项目」「导入画板」「导入批注文件」选择 JSON。完整项目和单画板格式不同。可分别使用[订单项目](../../examples/orders.json)和 [TIDE 画板](../../examples/tide.json)检验。
- 在「交付」点「导出独立 HTML」。浏览器下载以项目名命名的网页，项目没有名字时叫 `blood-canvas.html`，同时沿用原有复制行为。浏览器可能拒绝剪贴板写入，下载不依赖复制成功。只在信任来源时打开网页。评审者在下载的原型里点「批注」，写好后下载 JSON，再由设计者回到同一项目导入。
- 文件选择依赖明确的用户操作。若浏览器没有自动打开原生选择器，可在弹出的对话框中点选择文件或取消。文件读取和图片转换在浏览器本地完成，不会提交到服务器。大型项目可能超出浏览器本地存储配额，请另存项目备份。

| 应用发起的请求 | 成功返回的 UTF-8 字节 | 上限 |
|---|---|---|
| `bc-import/image` | `{w,h,image,preview}` 图片包 | 8 MiB |
| `bc-import/board` | 单画板 JSON | 8 MiB |
| `bc-import/project` | 可编辑项目 JSON | 16 MiB |
| `bc-import/reviews` | 同一项目的评审批注 JSON | 1 MiB |

`bc-now` 不选文件，立即返回当前毫秒时间与时区分钟数，供改动记录使用。

仅上表四个资源名走文件选择。文件缺失、取消、格式错误或超限时，以同名请求返回失败，由应用的 `Msg.Device` 处理。普通资源和非 HTML 剪贴板操作保持原行为。

## 键盘、手势和输入框外观

Blood 的网页宿主目前只转发少数按键，丢掉带 ⌘ 的键、修饰键、触控板信息和右键，也不告诉页面输入框里文字的样式。[适配器](adapter.js)按原生宿主的事件格式（`ui_host_abi.h`）补上，改的都是 `build/web` 里的生成文件：`window.js` 包一层 `canvasControls`，`host.js` 加一行把 `send` 交出来。

- 没有输入框占用键盘时，字母、方向键、Delete、Esc、空格，以及 ⌘Z、⇧⌘Z、⌘A、⌘C、⌘X、⌘V、⌘K、⌘\、⌘↩、⌥⌘↩ 交给画布（Windows 和 Linux 用 Ctrl）。输入框里照常打字、撤销和使用输入法，只有上下键和 ⌘K、⌘\、⌘↩ 交给应用。
- ⌘R、⌘D、⌘G、⌘L、⇧⌘H 等留给浏览器，网页版请用菜单里的同名命令。
- 双指滚动平移，捏合和 ⌘ 加滚轮在指针处缩放。普通鼠标滚轮也是平移。浏览器不区分它和触控板。
- 正在修改的文字沿用画布上最后一次画出的字号、字重、颜色和对齐。

应当在上游修掉，修好后删去这里对应的部分：

| 上游 | 缺什么 |
|---|---|
| Blood `web/js/host.js` 键盘 | 焦点在无名控件上时字母不转发；带 ⌘、⌥、⌃ 的键全部忽略，没有按键重复和松开事件 |
| Blood `web/js/host.js` 滚轮 | 忽略 ⌃ 和 ⌘，没有设 `UI_WHEEL_PRECISE`，应用只能当成鼠标滚轮 |
| Blood `web/js/host.js` 指针 | 移动、按下、松开的修饰键一直为 0，右键和中键不发送 |
| Blood 网页控件数据 | `TEXT_FIELD` 不带字体、颜色、对齐和内边距 |
| FastBlood `web/index.html` | `#surface input` 把所有输入框固定为 15px、#111、左右 12px |
| Blood `web/js/host.js` 浮层 | 菜单打开时，底层输入框的提示文字不显示 |

## 回归测试

需要 Node.js、`playwright-core` 和独立 Chromium。测试使用新的浏览器上下文，不使用用户浏览器的登录信息和窗口。

```sh
testdir=$(mktemp -d)
npm install --prefix "$testdir" playwright-core
"$testdir/node_modules/.bin/playwright-core" install chromium
export NODE_PATH="$testdir/node_modules"
node platform/web/test.cjs
node platform/web/smoke.cjs
```

- `test.cjs` 在浏览器中加载实际构建的 `window.js`，只替换 WASM 桥接以发送可控的请求。覆盖四个入口、取消、非法图片、超限 JSON、普通资源、剪贴板和 HTML 下载，以及按键、输入法、浏览器快捷键、滚动、捏合、右键和输入框外观。可选设置 `WEBKIT` 指向 Playwright WebKit 的启动脚本，以运行同一组适配器用例。
- `smoke.cjs` 在临时目录复制整个构建产物，绑定本机随机端口，运行实际 WASM。点击插入，选择红色 PNG，检查已保存的图层和预览色值，并对最终画面取样。继续验证导出 HTML、离线打开、跳转、批注导出回传、打开订单项目和应用 TIDE 画板。即使图层数据正确，画面没有显示红色像素也会导致测试失败。末尾用临时测试配置分别检查椭圆内外、双色预览的两侧和半透明像素。退出后释放端口并移除临时副本。

已有 Chromium 时，设置 `CHROMIUM` 指向可执行文件即可复用。设置 `SHOT=/tmp/blood-canvas.png` 可额外保存末帧和图片导入后的界面截图。浏览器层的通过结果不代表原生移动端或真机通过。
- `walk.cjs` 像真人一样走一遍：打开示例、选中、改字、拖动、缩放、平移、撤销、播放、导出并打开网页，覆盖 1440×900 与 1040×720、浅色与深色系统外观，约 70 秒。每一步存一张图（`OUT` 指定目录），最后列出全部问题；有问题时退出码为 1。`VIEW=1440-light` 只走一种窗口。控件名称集中写在 `smoke.cjs` 开头的 `UI` 表。
