// A plain window over the place where the bench window is, so that macOS counts that one as hidden.
// Argument: seconds to stay.
import AppKit
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let w = NSWindow(contentRect: NSScreen.screens[0].frame, styleMask: [.borderless], backing: .buffered, defer: false)
w.backgroundColor = .darkGray
w.isOpaque = true
w.level = .floating
w.ignoresMouseEvents = true
w.orderFrontRegardless()
DispatchQueue.main.asyncAfter(deadline: .now() + Double(CommandLine.arguments[1])!) { exit(0) }
app.run()
