// Compares pictures of the interface. See README.md.
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

/// Smaller differences are rounding of the graphics card, not a change of the interface.
let quiet = 6
/// The size of the fields in which changes are gathered, in points.
let field = 8

struct Picture {
    var w: Int, h: Int
    var px: [UInt8]
}

struct Trouble: Error { let words: String }

func read(_ path: String) throws -> Picture {
    guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { throw Trouble(words: "cannot read \(path)") }
    let w = image.width, h = image.height
    var px = [UInt8](repeating: 255, count: w * h * 4)
    let drawn = px.withUnsafeMutableBytes { raw -> Bool in
        guard let c = CGContext(data: raw.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                                space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return false }
        c.interpolationQuality = .none
        c.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        return true
    }
    guard drawn else { throw Trouble(words: "cannot read \(path)") }
    return Picture(w: w, h: h, px: px)
}

func write(_ p: Picture, _ path: String) throws {
    var px = p.px
    let image = px.withUnsafeMutableBytes { raw in
        CGContext(data: raw.baseAddress, width: p.w, height: p.h, bitsPerComponent: 8, bytesPerRow: p.w * 4,
                  space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)?.makeImage()
    }
    guard let image, let to = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, UTType.png.identifier as CFString, 1, nil)
    else { throw Trouble(words: "cannot write \(path)") }
    CGImageDestinationAddImage(to, image, nil)
    guard CGImageDestinationFinalize(to) else { throw Trouble(words: "cannot write \(path)") }
}

/// One pixel for each point: the mean of four. A hairline that moves by half a point still shows.
func halved(_ p: Picture) -> Picture {
    let w = p.w / 2, h = p.h / 2
    var px = [UInt8](repeating: 255, count: w * h * 4)
    p.px.withUnsafeBufferPointer { a in
        for y in 0..<h { for x in 0..<w { for k in 0..<3 {
            let i = (2 * y * p.w + 2 * x) * 4 + k
            px[(y * w + x) * 4 + k] = UInt8((Int(a[i]) + Int(a[i + 4]) + Int(a[i + p.w * 4]) + Int(a[i + p.w * 4 + 4]) + 2) / 4)
        } } }
    }
    return Picture(w: w, h: h, px: px)
}

struct Box { var x: Int, y: Int, r: Int, b: Int }

/// Changed pixels, and the places they lie in. Fields that touch are one place.
func changes(_ a: Picture, _ b: Picture) -> (Int, [Box]) {
    let across = (a.w + field - 1) / field, down = (a.h + field - 1) / field
    var hit = [Bool](repeating: false, count: across * down)
    var n = 0
    a.px.withUnsafeBufferPointer { p in b.px.withUnsafeBufferPointer { q in
        for y in 0..<a.h { for x in 0..<a.w {
            let i = (y * a.w + x) * 4
            let far = max(abs(Int(p[i]) - Int(q[i])), abs(Int(p[i + 1]) - Int(q[i + 1])), abs(Int(p[i + 2]) - Int(q[i + 2])))
            if far > quiet { n += 1; hit[y / field * across + x / field] = true }
        } }
    } }
    var places: [Box] = []
    for start in 0..<hit.count where hit[start] {
        var box = Box(x: across, y: down, r: 0, b: 0), todo = [start]
        hit[start] = false
        while let i = todo.popLast() {
            let x = i % across, y = i / across
            box = Box(x: min(box.x, x), y: min(box.y, y), r: max(box.r, x + 1), b: max(box.b, y + 1))
            for v in max(0, y - 1)...min(down - 1, y + 1) { for u in max(0, x - 1)...min(across - 1, x + 1) where hit[v * across + u] {
                hit[v * across + u] = false
                todo.append(v * across + u)
            } }
        }
        places.append(Box(x: box.x * field, y: box.y * field, r: min(a.w, box.r * field), b: min(a.h, box.b * field)))
    }
    return (n, places)
}

/// The new picture, pale, with a red frame around each changed place, where it keeps its colours.
func marked(_ p: Picture, _ places: [Box]) -> Picture {
    var out = p
    for i in 0..<p.w * p.h { for k in 0..<3 { out.px[i * 4 + k] = UInt8(155 + Int(p.px[i * 4 + k]) * 100 / 255) } }
    for c in places {
        for y in max(0, c.y - 3)..<min(p.h, c.b + 3) { for x in max(0, c.x - 3)..<min(p.w, c.r + 3) {
            let i = (y * p.w + x) * 4
            let edge = y < c.y - 1 || y > c.b || x < c.x - 1 || x > c.r
            for k in 0..<3 { out.px[i + k] = edge ? [229, 45, 60][k] : p.px[i + k] }
        } }
    }
    return out
}

func names(_ dir: String) -> [String] {
    ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".png") }.map { String($0.dropLast(4)) }.sorted()
}

/// A state that did not open looks like the one it began from. Such a picture proves nothing.
func twins(_ now: String) -> [String] {
    var seen: [Data: String] = [:], out: [String] = []
    for name in names(now) {
        guard let p = try? read("\(now)/\(name).png") else { continue }
        let raw = Data(p.px)
        if let old = seen[raw] { out.append("\(name): looks the same as \(old), so its state did not open") } else { seen[raw] = name }
    }
    return out
}

func check(_ now: String, _ kept: String, _ out: String) throws -> Bool {
    let files = FileManager.default
    try? files.removeItem(atPath: out)
    try files.createDirectory(atPath: out, withIntermediateDirectories: true)
    let all = Array(Set(names(now)).union(names(kept))).sorted()
    var lines = [String?](repeating: nil, count: all.count)
    let lock = NSLock()
    DispatchQueue.concurrentPerform(iterations: all.count) { i in
        let name = all[i]
        var line: String?
        do {
            if !files.fileExists(atPath: "\(now)/\(name).png") { line = "\(name): is kept, but was not drawn" }
            else if !files.fileExists(atPath: "\(kept)/\(name).png") { line = "\(name): is new and not kept yet" }
            else {
                let new = halved(try read("\(now)/\(name).png")), old = try read("\(kept)/\(name).png")
                if new.w != old.w || new.h != old.h { line = "\(name): \(old.w)x\(old.h) became \(new.w)x\(new.h)" }
                else {
                    let (n, places) = changes(old, new)
                    if n > 0 {
                        try write(marked(new, places), "\(out)/\(name).png")
                        let where_ = places.prefix(4).map { "\($0.x),\($0.y) \($0.r - $0.x)x\($0.b - $0.y)" }.joined(separator: "; ")
                        line = "\(name): \(n) pixels in \(places.count) places (\(where_)\(places.count > 4 ? "; ..." : ""))  \(out)/\(name).png"
                    }
                }
            }
        } catch { line = "\(name): \((error as? Trouble)?.words ?? "\(error)")" }
        lock.lock(); lines[i] = line; lock.unlock()
    }
    let bad = twins(now) + lines.compactMap { $0 }
    for b in bad { print(b) }
    print(bad.isEmpty ? "\(all.count) pictures look as kept" : "\(bad.count) faults in \(all.count) pictures. If a change is meant: tools/look/run.sh keep NAME ...")
    return bad.isEmpty && !all.isEmpty
}

func keep(_ now: String, _ kept: String, _ which: [String]) throws {
    try FileManager.default.createDirectory(atPath: kept, withIntermediateDirectories: true)
    // All are read before the first is written.
    let pictures = try which.map { ($0, halved(try read("\(now)/\($0).png"))) }
    for (name, p) in pictures { try write(p, "\(kept)/\(name).png"); print("kept \(name)") }
}

/// The box around a point, in points: how far its colour reaches without a break. Words and icons do not break it,
/// a border or another background does. So a point on the plain ground of a part gives the part without its border.
func box(_ p: Picture, _ x: Double, _ y: Double, _ scale: Double) -> [Double]? {
    let cx = Int(x * scale), cy = Int(y * scale)
    guard cx >= 0, cy >= 0, cx < p.w, cy < p.h else { return nil }
    let at = (cy * p.w + cx) * 4
    func same(_ x: Int, _ y: Int) -> Bool {
        let i = (y * p.w + x) * 4
        return (0..<3).allSatisfy { abs(Int(p.px[i + $0]) - Int(p.px[at + $0])) <= 2 }
    }
    // Everything of that colour that hangs together with the point.
    var seen = [Bool](repeating: false, count: p.w * p.h), todo = [(cx, cy)]
    seen[cy * p.w + cx] = true
    var l = cx, r = cx, t = cy, b = cy
    while let (u, v) = todo.popLast() {
        l = min(l, u); r = max(r, u); t = min(t, v); b = max(b, v)
        for (a, c) in [(u - 1, v), (u + 1, v), (u, v - 1), (u, v + 1)] where a >= 0 && c >= 0 && a < p.w && c < p.h && !seen[c * p.w + a] && same(a, c) {
            seen[c * p.w + a] = true
            todo.append((a, c))
        }
    }
    return [Double(l) / scale, Double(t) / scale, Double(r - l + 1) / scale, Double(b - t + 1) / scale]
}

func numbers(_ path: String) throws -> [String: [Double]] {
    guard let raw = FileManager.default.contents(atPath: path), let d = try? JSONSerialization.jsonObject(with: raw) as? [String: Any] else { throw Trouble(words: "cannot read \(path)") }
    return d.compactMapValues { ($0 as? [Any])?.compactMap { ($0 as? NSNumber)?.doubleValue } }
}

/// `points` has for each part a place inside it, or its box when it was measured by hand.
func reference(_ now: String, _ dir: String) throws {
    let all = names(dir)
    if all.isEmpty { print("No reference pictures in \(dir). tools/look/README.md says how to add them."); return }
    let pad = { (s: String, n: Int) in s.padding(toLength: max(n, s.count), withPad: " ", startingAt: 0) }
    for name in all {
        let ours = try numbers("\(now)/\(name).json"), points = try numbers("\(dir)/\(name).json"), p = try read("\(dir)/\(name).png")
        guard let width = Double(name.prefix { $0 != "-" }) else { throw Trouble(words: "\(name): the name begins with the width of the window, such as 1280-start") }
        let scale = Double(p.w) / width
        print("\n\(name)   theirs, ours, ours minus theirs; in points")
        print("  \(pad("part", 16))\(["wide", "high", "left", "top", "right", "bottom"].map { pad($0, 22) }.joined())")
        for (part, at) in points.sorted(by: { $0.key < $1.key }) {
            guard let mine = ours[part], mine.count == 4 else { print("  \(pad(part, 16))not in our picture of this state"); continue }
            guard let their = at.count == 4 ? at : at.count == 2 ? box(p, at[0], at[1], scale) : nil else { print("  \(pad(part, 16))has no place in the picture"); continue }
            let h = Double(p.h) / scale, all = [their, mine].enumerated().map { i, b in [b[2], b[3], b[0], b[1], width - b[0] - b[2], (i == 0 ? h : 800) - b[1] - b[3]] }
            print("  \(pad(part, 16))\(zip(all[0], all[1]).map { pad(String(format: "%.1f %.1f %+.1f", $0, $1, $1 - $0), 22) }.joined())")
        }
    }
}

do {
    let a = CommandLine.arguments
    switch a.count > 1 ? a[1] : "" {
    case "check" where a.count == 5: exit(try check(a[2], a[3], a[4]) ? 0 : 1)
    case "keep" where a.count > 4: try keep(a[2], a[3], Array(a[4...]))
    case "reference" where a.count == 4: try reference(a[2], a[3])
    case "measure" where a.count >= 5:
        let p = try read(a[2]), scale = a.count > 5 ? Double(a[5]) ?? 2 : 2
        guard let x = Double(a[3]), let y = Double(a[4]), let b = box(p, x, y, scale) else { throw Trouble(words: "no such place in the picture") }
        print(String(format: "left %.1f  top %.1f  wide %.1f  high %.1f", b[0], b[1], b[2], b[3]))
    default: throw Trouble(words: "check NOW KEPT OUT | keep NOW KEPT NAME ... | reference NOW DIR | measure PICTURE X Y [SCALE]")
    }
} catch { FileHandle.standardError.write("\((error as? Trouble)?.words ?? "\(error)")\n".data(using: .utf8)!); exit(2) }
