# iOS 模拟器的 UIScene 入口

Apple 的 [TN3187](https://developer.apple.com/documentation/technotes/tn3187-migrating-to-the-uikit-scene-based-life-cycle) 说明新版 SDK 要求采用 UIScene。FastBlood 当前生成的 iOS 入口在应用代理中创建 UIWindow。此目录仅替换模拟器启动入口，复用同一份 Blood 静态库、BloodViewController、Metal 适配器与 Application Support/state.json 存档。只支持一个场景，避免多窗口同时写同一份存档。

## 构建和验收

在 Apple Silicon Mac 上使用安装了模拟器 SDK 的 Xcode，从仓库根目录执行。以下命令只操作名为 Blood Canvas QA 且 UDID 匹配的测试模拟器。安装时会重启该模拟器内的 Blood Canvas，保留其数据。

```sh
export PATH="$HOME/.blood/bin:$PWD/../fastblood/bin:$PATH"
platform/ios/build.sh
xcrun simctl list devices available | grep "Blood Canvas QA"
# 填入上一行输出中的 UDID
device="<UDID>"
platform/ios/smoke.sh build/ios-scene/bloodcanvas.app "$device"
```

已有 `fastblood build ios` 产物时可执行 `platform/ios/build.sh --relink`。输出到 build/ios-scene，不修改 .fastblood 或 build/ios。若没有专用 QA 模拟器，先在 Xcode 中创建名为 Blood Canvas QA 的 iPhone。脚本会启动该测试模拟器。原始入口的对照命令为 `platform/ios/smoke.sh build/ios/bloodcanvas.app "$device"`。检查启动后至少 6 秒进程仍存活，并人工核对 build/ios-scene/startup.png 中的应用画面。

## 2026-12-30 对照

在同一台 iPhone 17 模拟器、iOS 27.2、同一 libapp.a 下，原入口启动后退出，日志包含 `UIScene life cycle is required for apps built with this SDK`。仅替换入口并写入 UIApplicationSceneManifest 后，进程通过 6 秒检查，截图显示 ORBIT 样稿及紧凑版工具区。该检查未覆盖触摸、模型请求、剪贴板或真机安装。模拟器构建不能部署到真机。

随后用新建的同型号模拟器验证首次安装，确认 62% 下显示夜跑样例、立即报名按钮和下一块画板，完整截图见本次本机产物 `build/ios-scene/startup.png`。首次启动与恢复旧稿分开验证，没有清空原模拟器的存档。


## 椭圆绘制回归

在 1206 × 2622 的 iPhone 17 模拟器、默认夜跑首屏和 62% 倍率下运行 `swift platform/ios/check-hero.swift build/ios-scene/startup.png`。首次检查环内有 2,168 个亮像素，原因是三角形抗锯齿边缘透出下一层。为不透明椭圆改用相邻覆盖的扫描线后，同一 3,200 像素采样区降至 0 个。其他分辨率或画面需改用相应采样区域。
