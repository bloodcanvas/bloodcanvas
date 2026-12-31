// On which screen the bench window is, how often that screen shows a picture, and when the desktop is switched.
// A window on another desktop is measured without a screen, and while a desktop slides away macOS hands out no pictures.
// Argument: the name of the program that owns the window. Prints a line for each change until it is stopped.
import AppKit
let owner = CommandLine.arguments[1]
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
func now() -> UInt64 { clock_gettime_nsec_np(CLOCK_UPTIME_RAW) }
NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.activeSpaceDidChangeNotification, object: nil, queue: nil) { _ in
  print("{\"switched\":\(now())}"); fflush(stdout)
}
var last = ""
Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { _ in
  let all = CGWindowListCopyWindowInfo([.optionAll], kCGNullWindowID) as? [[String: Any]] ?? []
  // The program has other windows that are never shown; the bench window is the one that is seen, if any is.
  var line = ""
  for w in all where w[kCGWindowOwnerName as String] as? String == owner {
    guard let b = w[kCGWindowBounds as String] as? [String: Any], let r = CGRect(dictionaryRepresentation: b as CFDictionary), r.width >= 900 else { continue }
    var id = CGDirectDisplayID(0), n = UInt32(0)
    CGGetDisplaysWithPoint(CGPoint(x: r.midX, y: r.midY), 1, &id, &n)
    let hz = NSScreen.screens.first { $0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? CGDirectDisplayID == id }?.maximumFramesPerSecond ?? 0
    let seen = w[kCGWindowIsOnscreen as String] as? Bool ?? false
    if seen || line.isEmpty { line = "\"hz\":\(hz),\"seen\":\(seen)}" }
    if seen { break }
  }
  if line != last && !line.isEmpty { last = line; print("{\"where\":\(now()),\(line)"); fflush(stdout) }
}
app.run()
