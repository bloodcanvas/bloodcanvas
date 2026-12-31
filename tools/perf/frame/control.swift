// A window that only fills itself with a colour: how long does macOS take to hand out the next picture to draw into?
// It has no code of the app. When it waits at the same moment as the app, the cause lies outside the app.
// Argument: seconds to run. Prints a line for each wait of more than 50 ms.
import AppKit
import Metal
import QuartzCore
let app = NSApplication.shared
app.setActivationPolicy(.regular)
let w = NSWindow(contentRect: NSRect(x: 200, y: 200, width: 500, height: 300), styleMask: [.titled], backing: .buffered, defer: false)
let layer = CAMetalLayer()
let dev = MTLCreateSystemDefaultDevice()!
layer.device = dev; layer.pixelFormat = .bgra8Unorm; layer.maximumDrawableCount = 3
layer.drawableSize = CGSize(width: 1000, height: 600)
w.contentView!.wantsLayer = true; w.contentView!.layer = layer
w.level = .floating
w.orderFrontRegardless()
let q = dev.makeCommandQueue()!
let end = clock_gettime_nsec_np(CLOCK_UPTIME_RAW) + UInt64(Double(CommandLine.arguments[1])! * 1e9)
var n = 0
while clock_gettime_nsec_np(CLOCK_UPTIME_RAW) < end {
  autoreleasepool {
    while let e = app.nextEvent(matching: .any, until: .distantPast, inMode: .default, dequeue: true) { app.sendEvent(e) }
    let a = clock_gettime_nsec_np(CLOCK_UPTIME_RAW)
    let d = layer.nextDrawable()
    let b = clock_gettime_nsec_np(CLOCK_UPTIME_RAW)
    n += 1
    if b - a > 50_000_000 { print("{\"control\":\(n),\"at\":\(b),\"wait\":\(b - a)}"); fflush(stdout) }
    guard let d else { return }
    let p = MTLRenderPassDescriptor()
    p.colorAttachments[0].texture = d.texture; p.colorAttachments[0].loadAction = .clear; p.colorAttachments[0].storeAction = .store
    p.colorAttachments[0].clearColor = MTLClearColor(red: Double(n % 100) / 100, green: 0.5, blue: 0.5, alpha: 1)
    let c = q.makeCommandBuffer()!; c.makeRenderCommandEncoder(descriptor: p)!.endEncoding(); c.present(d); c.commit()
  }
}
print("{\"frames\":\(n)}")
