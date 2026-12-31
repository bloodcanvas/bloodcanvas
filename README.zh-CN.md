# Blood Canvas

[English](README.md)

用 Blood 和 FastBlood 编写的本地优先原型编辑器。面向手机 App 和桌面 Web 设计，采用同一份可编辑画板、控件与交互数据。手工设计、播放和导出无需账号或模型。项目仍在开发中。

## 直接体验

下载 HTML 后在支持 JavaScript 的浏览器里打开。文件内含界面、图片和播放器，不依赖服务器。示例中的报名、订单操作只模拟跳转。

| 示例 | 独立演示 | 可编辑项目 |
|---|---|---|
| 手机 · 沿江夜跑 | [活动详情 → 确认报名 → 报名成功](examples/night-run.html) | [night-run.json](examples/night-run.json) |
| Web · 订单管理 | [订单列表 → 订单详情 → 取消确认](examples/orders.html) | [orders.json](examples/orders.json) |

演示时点「批注」后在页面上选点，输入意见并保存。可修改或删除，再点「导出批注」下载 JSON。作者在同一项目的「交付」中导入，按图层定位、去重并标记处理。批注存在演示页内存中，关闭前请导出。工作区便签只保存在作者设备。

## 构建与运行

开发基线为 Blood 0.0.26 和 [FastBlood](https://github.com/fastagi/fastblood) 提交 f7b2505de44f7a5f81eeda718476810dd12daed3。将编译好的 FastBlood 放到本仓库旁，或把它的 bin 目录放进 PATH。平台增强脚本需要 Python 3。

```sh
export PATH="$HOME/.blood/bin:$PWD/../fastblood/bin:$PATH"
fastblood check
python3 -B platform/macos/build.py
open build/macos/BloodCanvas.app
```

| 环境 | 命令 | 范围 |
|---|---|---|
| macOS | [增强版构建](platform/macos/README.md) | 系统打开和保存面板，支持图片、项目、画板、批注、SVG 和 HTML。本机临时签名，未公证 |
| Web | [platform/web/build.sh](platform/web/README.md) | 构建 WASM 和浏览器文件适配器，使用本机 HTTP 服务器打开编辑器 |
| Android | `fastblood build android` | 需 Android SDK、NDK、JDK，产物为测试用 APK |
| iOS | [platform/ios/build.sh](platform/ios/README.md) | 为 arm64 模拟器增加 UIScene 入口，兼容 iOS 27.2 |
| 基础桌面 | `fastblood dev` 或 `fastblood build` | 热更新与文本剪贴板，可配合[离线文件助手](tools/transfer.html)使用 |

Android 与 iOS 的 FastBlood 宿主暂未提供系统文件和模型网络桥接。手机端评审首选浏览器打开独立 HTML。桌面与 Web 编辑器在窄窗口改用单面板布局。

## 做出一条流程

1. **开始**　初次启动显示夜跑样例。点「播放」体验跳转。已有存档优先恢复。点左侧「+ App」「+ Web」添加空白画板；在「设计」修改名称和宽高。AI 栏也有两套离线示例，追加示例会保留原来的画板。
2. **编辑**　用「插入」添加控件、图形与图片。双击可选中容器内部图层，右栏改文案、填色、描边、透明度。Shift 加选或从空白处框选，选中多个图层后可对齐、均分、横纵堆叠或解除容器。子项可切换固定和填充宽度。
3. **导航**　按住空格拖动平移，滚轮围绕指针缩放，触控板双指平移。V 选择，H 手形，R 绘制矩形，O 绘制椭圆，T 后点一下画板就能打字。方向键微调，Shift 加方向键移动 10 点。按住 Option 拖动可复制，按住 Control 暂停吸附。点「总览」「选区」或百分比调整视口。
4. **连接**　在「原型」中设置起点，选一个按钮或图层，拖右侧连接点到目标板，或在面板里选目标。可以设置返回、回起点。目标画板已删除的跳转不会带进 HTML，导出时会说出是哪一处。
5. **交付**　保存可编辑项目作为源文件。独立 HTML 只带从起点可达的画板和可见图层，不含便签、隐藏图层、未采用的候选和历史。公开前请核对可见内容。单板 SVG 和旧版 [TIDE JSON](examples/tide.json) 仍可使用。

## 模型与隐私

- 桌面本机模型通过 Ollama 的 `127.0.0.1:11434` 提供。点「规划 App」或「规划 Web」时用 Qwen 起草，确认前可修改 1–8 屏的顺序、标题、按钮和起点。未接入模型也可编辑草稿并使用「离线创建」。
- 「确认并比稿」将需求和确认的页面计划并发交给本机 qwen2.5:1.5b、translategemma:4b，再由 Blood 生成可编辑图层。模型可能返回相似方向、错误文案或超时。各自可重试，采用时另加一组画板，撤销一次还原。选区改色与圆角请求只读对象类型、色号、圆角和需求，保留原链接。
- 使用外部助手时，手工选定发送内容，留意助手自己的数据处理设置。完整项目和旧版提示词可能包含隐藏草稿，请勿放入密钥、真实个人资料和其他敏感信息。
- 自动存档使用明文。macOS 默认路径为 `~/Library/Application Support/com.fastagi.bloodcanvas/state.json`。同一目录请一次只打开一个实例；可设置 `FASTBLOOD_DATA` 隔离测试。最近 48 步历史只保存在运行内存中，未变的图层只存一份。Web 本地存储有容量限制，大图项目请定期另存。
- 图片输入为 PNG、JPEG 或 WebP，编辑器使用低分辨率预览，导出内嵌转换后的 PNG。图片传输包上限 8 MiB，单个项目上限 16 MiB。详见[文件与评审指南](tools/transfer.md)。

## 用 Codex 或其他助手改选区

选择可编辑的文字、按钮或图形，在「AI → 复制选区 JSON」导出当前范围，保存为 selection.json。只改 intent 和各项 after，或让助手用 [Canvas CLI](tools/canvas/README.md) 创建候选文件。回到同一会话、同一画板，在 AI 面板导入提案、检查逐项差异并勾选采用。采用或放弃后须重新导出选区。外部助手无需得到完整项目；同一选区可以生成多个独立候选，采纳后一次撤销即可回退。

```sh
python3 tools/canvas/canvas.py read examples/night-run.json
python3 tools/canvas/canvas.py check examples/orders.json
python3 tools/canvas/canvas.py spec examples/night-run.json --frame 1 --node 36
```

## 工程与验证

[对话与 MCP 接口](docs/v1-chat.md) · [交接格式](docs/handoff-spec.md) · [性能基准](tools/perf/README.md) · [模型 CLI](tools/README.md)

```sh
fastblood check
python3 -B -m unittest discover -s tools -v
python3 -B tools/demo.py --check
python3 -B tools/canvas/test_cli.py
platform/macos/test.sh
```

示例由实际 Blood 导出器生成。跨浏览器验收需安装测试专用 Playwright 依赖，步骤见 [Web 适配与端到端测试](platform/web/README.md)。

## 许可

源码公开，不是开源软件。公司可以免费自建和内部使用，你用它做的设计完全归你。未经商业授权，不能出售本软件、做成收费的托管服务，也不能去掉我们的名称和标志。以[许可证](LICENSE.md)全文为准。
