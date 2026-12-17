import Foundation
import CoreGraphics
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers
import Vision

/// Native macOS multi-display ScreenCaptureKit + local Apple Vision OCR helper for Shadow Copilot.

struct StatusOutput: Encodable {
    let ok: Bool
    let authorized: Bool
    let note: String
}

struct CaptureOutput: Encodable {
    let ok: Bool
    let authorized: Bool
    let changed: Bool
    let dhash: String
    let hamming: Int
    let saved_keyframe: Bool
    let image_path: String
    let image_bytes: Int
    let ocr_text: String
    let focus_ocr_text: String
    let ocr_lines: Int
    let duration_ms: Int
    let error: String
}

func printJSON<T: Encodable>(_ value: T) {
    let enc = JSONEncoder()
    enc.outputFormatting = [.withoutEscapingSlashes]
    if let data = try? enc.encode(value), let str = String(data: data, encoding: .utf8) {
        print(str)
    } else {
        print("{\"ok\":false,\"error\":\"json_encode_failed\"}")
    }
}

func parseArgs(_ args: [String]) -> [String: String] {
    var result: [String: String] = [:]
    var i = 0
    while i < args.count {
        let key = args[i]
        if key.hasPrefix("--") {
            let name = String(key.dropFirst(2))
            if i + 1 < args.count && !args[i + 1].hasPrefix("--") {
                result[name] = args[i + 1]
                i += 2
            } else {
                result[name] = "true"
                i += 1
            }
        } else {
            i += 1
        }
    }
    return result
}

/// Computes a 64-bit difference hash (dHash) over a 9x8 grayscale downscale.
func computeDHash(_ image: CGImage) -> UInt64 {
    let width = 9
    let height = 8
    var pixels = [UInt8](repeating: 0, count: width * height)
    let colorSpace = CGColorSpaceCreateDeviceGray()
    guard let ctx = CGContext(
        data: &pixels,
        width: width,
        height: height,
        bitsPerComponent: 8,
        bytesPerRow: width,
        space: colorSpace,
        bitmapInfo: CGImageAlphaInfo.none.rawValue
    ) else {
        return 0
    }
    ctx.interpolationQuality = .low
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))

    var hash: UInt64 = 0
    var bit: UInt64 = 0
    for y in 0..<height {
        for x in 0..<(width - 1) {
            let left = pixels[y * width + x]
            let right = pixels[y * width + x + 1]
            if left > right {
                hash |= (1 << bit)
            }
            bit += 1
        }
    }
    return hash
}

func hammingDistance(_ a: UInt64, _ b: UInt64) -> Int {
    return (a ^ b).nonzeroBitCount
}

func resizeImage(_ image: CGImage, maxWidth: Int) -> CGImage {
    guard image.width > maxWidth, maxWidth > 0 else { return image }
    let scale = Double(maxWidth) / Double(image.width)
    let newWidth = maxWidth
    let newHeight = max(1, Int(Double(image.height) * scale))
    let colorSpace = image.colorSpace ?? CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(
        data: nil,
        width: newWidth,
        height: newHeight,
        bitsPerComponent: 8,
        bytesPerRow: 0,
        space: colorSpace,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else {
        return image
    }
    ctx.interpolationQuality = .medium
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: newWidth, height: newHeight))
    return ctx.makeImage() ?? image
}

func saveCompressedJPEG(_ image: CGImage, to url: URL, maxWidth: Int, quality: Double) -> Int {
    let scaled = resizeImage(image, maxWidth: maxWidth)
    let parent = url.deletingLastPathComponent()
    try? FileManager.default.createDirectory(at: parent, withIntermediateDirectories: true)
    guard let dest = CGImageDestinationCreateWithURL(
        url as CFURL,
        UTType.jpeg.identifier as CFString,
        1,
        nil
    ) else {
        return 0
    }
    let opts: [CFString: Any] = [
        kCGImageDestinationLossyCompressionQuality: max(0.2, min(0.95, quality))
    ]
    CGImageDestinationAddImage(dest, scaled, opts as CFDictionary)
    guard CGImageDestinationFinalize(dest) else { return 0 }
    let attrs = try? FileManager.default.attributesOfItem(atPath: url.path)
    return (attrs?[.size] as? Int) ?? 0
}

func cropNormalized(_ image: CGImage, spec: String) -> CGImage {
    let parts = spec.split(separator: ",").compactMap { Double($0.trimmingCharacters(in: .whitespaces)) }
    guard parts.count == 4 else { return image }
    let nx = max(0.0, min(0.95, parts[0]))
    let ny = max(0.0, min(0.95, parts[1]))
    let nw = max(0.05, min(1.0 - nx, parts[2]))
    let nh = max(0.05, min(1.0 - ny, parts[3]))
    let rect = CGRect(
        x: CGFloat(nx) * CGFloat(image.width),
        y: CGFloat(ny) * CGFloat(image.height),
        width: CGFloat(nw) * CGFloat(image.width),
        height: CGFloat(nh) * CGFloat(image.height)
    ).integral
    return image.cropping(to: rect) ?? image
}

func runVisionOCR(_ image: CGImage, fast: Bool = false) -> (text: String, lines: Int) {
    let request = VNRecognizeTextRequest()
    // Accurate mode is strongly recommended for crisp Chinese + English recognition.
    request.recognitionLevel = fast ? .fast : .accurate
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.usesLanguageCorrection = true

    let handler = VNImageRequestHandler(cgImage: image, options: [:])
    do {
        try handler.perform([request])
    } catch {
        return ("", 0)
    }

    guard let observations = request.results else { return ("", 0) }
    var lines: [String] = []
    lines.reserveCapacity(observations.count)
    for obs in observations {
        if let top = obs.topCandidates(1).first {
            let trimmed = top.string.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty {
                lines.append(trimmed)
            }
        }
    }
    return (lines.joined(separator: "\n"), lines.count)
}

@available(macOS 14.0, *)
func captureDisplayImage(_ display: SCDisplay, maxCaptureWidth: Int = 1440) async throws -> CGImage {
    let filter = SCContentFilter(display: display, excludingWindows: [])
    let config = SCStreamConfiguration()
    let capWidth = min(display.width, max(640, maxCaptureWidth))
    let scale = Double(capWidth) / Double(max(display.width, 1))
    config.width = capWidth
    config.height = max(1, Int(Double(display.height) * scale))
    config.showsCursor = false
    config.capturesAudio = false
    return try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
}

@available(macOS 14.0, *)
func captureAllDisplays(maxCaptureWidth: Int = 1440) async throws -> [(displayID: UInt32, image: CGImage)] {
    let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
    let displays = content.displays
    guard !displays.isEmpty else {
        throw NSError(domain: "ShadowScreen", code: 1, userInfo: [NSLocalizedDescriptionKey: "no_display_found"])
    }
    var out: [(displayID: UInt32, image: CGImage)] = []
    for d in displays {
        if let img = try? await captureDisplayImage(d, maxCaptureWidth: maxCaptureWidth) {
            out.append((displayID: d.displayID, image: img))
        }
    }
    guard !out.isEmpty else {
        throw NSError(domain: "ShadowScreen", code: 2, userInfo: [NSLocalizedDescriptionKey: "all_displays_capture_failed"])
    }
    return out
}

@main
struct ShadowScreenCLI {
    static func main() async {
        let argv = Array(CommandLine.arguments.dropFirst())
        let cmd = argv.first ?? "status"
        let opts = parseArgs(Array(argv.dropFirst()))

        switch cmd {
        case "status":
            let granted = CGPreflightScreenCaptureAccess()
            printJSON(StatusOutput(
                ok: true,
                authorized: granted,
                note: granted
                    ? "Screen Recording permission granted."
                    : "Not yet authorized. Run `shadow-copilot screen-auth` and enable Screen Recording in System Settings."
            ))

        case "authorize":
            let already = CGPreflightScreenCaptureAccess()
            if already {
                printJSON(StatusOutput(ok: true, authorized: true, note: "Screen Recording already authorized."))
                return
            }
            let grantedNow = CGRequestScreenCaptureAccess()
            printJSON(StatusOutput(
                ok: grantedNow,
                authorized: grantedNow,
                note: grantedNow
                    ? "Screen Recording permission granted."
                    : "Requested Screen Recording access. Enable your terminal / shadow-screen in System Settings > Privacy & Security > Screen & System Audio Recording, then re-run status."
            ))

        case "capture":
            let start = Date()
            let granted = CGPreflightScreenCaptureAccess()
            if !granted {
                printJSON(CaptureOutput(
                    ok: false,
                    authorized: false,
                    changed: false,
                    dhash: "",
                    hamming: 0,
                    saved_keyframe: false,
                    image_path: "",
                    image_bytes: 0,
                    ocr_text: "",
                    focus_ocr_text: "",
                    ocr_lines: 0,
                    duration_ms: Int(Date().timeIntervalSince(start) * 1000),
                    error: "screen_recording_not_authorized"
                ))
                return
            }

            guard #available(macOS 14.0, *) else {
                printJSON(CaptureOutput(
                    ok: false, authorized: true, changed: false, dhash: "", hamming: 0,
                    saved_keyframe: false, image_path: "", image_bytes: 0,
                    ocr_text: "", focus_ocr_text: "", ocr_lines: 0, duration_ms: 0, error: "macos_14_required"
                ))
                return
            }

            do {
                let capWidthOpt = Int(opts["cap-width"] ?? "1440") ?? 1440
                let allDisplays = (opts["all-displays"] != "false")
                let mouseDisplayID = UInt32(opts["mouse-display"] ?? "0") ?? 0
                let cropSpec = opts["crop"] ?? ""
                let focusCropSpec = opts["focus-crop"] ?? ""

                let captured = try await captureAllDisplays(maxCaptureWidth: capWidthOpt)
                let targets: [(displayID: UInt32, image: CGImage)]
                if allDisplays {
                    targets = captured
                } else if mouseDisplayID != 0, let matched = captured.first(where: { $0.displayID == mouseDisplayID }) {
                    targets = [matched]
                } else {
                    targets = [captured[0]]
                }

                var combinedHash: UInt64 = 0
                var processedTargets: [(index: Int, displayID: UInt32, image: CGImage)] = []
                for (idx, item) in targets.enumerated() {
                    let img = (!allDisplays && !cropSpec.isEmpty) ? cropNormalized(item.image, spec: cropSpec) : item.image
                    let h = computeDHash(img)
                    let shift = UInt64((idx * 13) % 64)
                    let rotated = (h << shift) | (h >> ((64 - shift) % 64))
                    combinedHash ^= rotated
                    processedTargets.append((index: idx + 1, displayID: item.displayID, image: img))
                }
                let dhashHex = String(format: "%016llx", combinedHash)

                let prevHex = opts["prev-dhash"] ?? ""
                let minHamming = Int(opts["min-hamming"] ?? "5") ?? 5
                let keyframeHamming = Int(opts["keyframe-hamming"] ?? "14") ?? 14
                let forceOCR = (opts["force"] == "true")
                let fastOCR = (opts["ocr-level"] == "fast")
                let allowKeyframe = (opts["allow-keyframe"] != "false")
                let forceKeyframe = (opts["force-keyframe"] == "true")
                let maxWidth = Int(opts["max-width"] ?? "1440") ?? 1440
                let quality = Double(opts["quality"] ?? "0.62") ?? 0.62
                let outJpg = opts["out-jpg"] ?? ""

                var dist = 64
                if !prevHex.isEmpty, let prevVal = UInt64(prevHex, radix: 16) {
                    dist = hammingDistance(combinedHash, prevVal)
                }

                if !forceOCR && !prevHex.isEmpty && dist < minHamming {
                    printJSON(CaptureOutput(
                        ok: true,
                        authorized: true,
                        changed: false,
                        dhash: dhashHex,
                        hamming: dist,
                        saved_keyframe: false,
                        image_path: "",
                        image_bytes: 0,
                        ocr_text: "",
                        focus_ocr_text: "",
                        ocr_lines: 0,
                        duration_ms: Int(Date().timeIntervalSince(start) * 1000),
                        error: ""
                    ))
                    return
                }

                // Parallel local Vision OCR across all displays + pinpoint click-focus crop
                let activeTarget = processedTargets.first(where: { mouseDisplayID != 0 && $0.displayID == mouseDisplayID }) ?? processedTargets[0]
                let focusImage: CGImage? = focusCropSpec.isEmpty ? nil : cropNormalized(activeTarget.image, spec: focusCropSpec)

                var focusText = ""
                let ocrResults: [(index: Int, displayID: UInt32, text: String, lines: Int)] = await withTaskGroup(
                    of: (isFocus: Bool, index: Int, displayID: UInt32, text: String, lines: Int).self
                ) { group in
                    if let fImg = focusImage {
                        group.addTask {
                            let res = runVisionOCR(fImg, fast: fastOCR)
                            return (isFocus: true, index: 0, displayID: activeTarget.displayID, text: res.text, lines: res.lines)
                        }
                    }
                    for item in processedTargets {
                        group.addTask {
                            let res = runVisionOCR(item.image, fast: fastOCR)
                            return (isFocus: false, index: item.index, displayID: item.displayID, text: res.text, lines: res.lines)
                        }
                    }
                    var collected: [(index: Int, displayID: UInt32, text: String, lines: Int)] = []
                    for await r in group {
                        if r.isFocus {
                            focusText = r.text
                        } else {
                            collected.append((index: r.index, displayID: r.displayID, text: r.text, lines: r.lines))
                        }
                    }
                    return collected.sorted { a, b in
                        let aActive = (mouseDisplayID != 0 && a.displayID == mouseDisplayID)
                        let bActive = (mouseDisplayID != 0 && b.displayID == mouseDisplayID)
                        if aActive != bActive { return aActive }
                        return a.index < b.index
                    }
                }

                var sections: [String] = []
                var totalLines = 0
                for r in ocrResults {
                    totalLines += r.lines
                    if r.text.isEmpty { continue }
                    if ocrResults.count > 1 {
                        let tag = (mouseDisplayID != 0 && r.displayID == mouseDisplayID)
                            ? "[Display \(r.index) · Active]"
                            : "[Display \(r.index)]"
                        sections.append("\(tag)\n\(r.text)")
                    } else {
                        sections.append(r.text)
                    }
                }
                let mergedOCR = sections.joined(separator: "\n\n")

                var saved = false
                var savedPath = ""
                var savedBytes = 0
                let shouldSaveKeyframe = allowKeyframe && !outJpg.isEmpty && (forceKeyframe || prevHex.isEmpty || dist >= keyframeHamming)
                if shouldSaveKeyframe {
                    let kfTarget = processedTargets.first(where: { mouseDisplayID != 0 && $0.displayID == mouseDisplayID }) ?? processedTargets[0]
                    let url = URL(fileURLWithPath: outJpg)
                    savedBytes = saveCompressedJPEG(kfTarget.image, to: url, maxWidth: maxWidth, quality: quality)
                    if savedBytes > 0 {
                        saved = true
                        savedPath = outJpg
                    }
                }

                printJSON(CaptureOutput(
                    ok: true,
                    authorized: true,
                    changed: true,
                    dhash: dhashHex,
                    hamming: dist,
                    saved_keyframe: saved,
                    image_path: savedPath,
                    image_bytes: savedBytes,
                    ocr_text: mergedOCR,
                    focus_ocr_text: focusText,
                    ocr_lines: totalLines,
                    duration_ms: Int(Date().timeIntervalSince(start) * 1000),
                    error: ""
                ))
            } catch {
                printJSON(CaptureOutput(
                    ok: false,
                    authorized: true,
                    changed: false,
                    dhash: "",
                    hamming: 0,
                    saved_keyframe: false,
                    image_path: "",
                    image_bytes: 0,
                    ocr_text: "",
                    focus_ocr_text: "",
                    ocr_lines: 0,
                    duration_ms: Int(Date().timeIntervalSince(start) * 1000),
                    error: error.localizedDescription
                ))
            }

        case "ocr":
            let start = Date()
            guard let imgPath = opts["image"], !imgPath.isEmpty else {
                printJSON(StatusOutput(ok: false, authorized: true, note: "Missing --image <path>"))
                return
            }
            let url = URL(fileURLWithPath: imgPath)
            guard let src = CGImageSourceCreateWithURL(url as CFURL, nil),
                  let cgImg = CGImageSourceCreateImageAtIndex(src, 0, nil) else {
                printJSON(StatusOutput(ok: false, authorized: true, note: "Could not load image at \(imgPath)"))
                return
            }
            let dhashHex = String(format: "%016llx", computeDHash(cgImg))
            let ocr = runVisionOCR(cgImg)
            printJSON(CaptureOutput(
                ok: true,
                authorized: true,
                changed: true,
                dhash: dhashHex,
                hamming: 64,
                saved_keyframe: false,
                image_path: imgPath,
                image_bytes: 0,
                ocr_text: ocr.text,
                focus_ocr_text: "",
                ocr_lines: ocr.lines,
                duration_ms: Int(Date().timeIntervalSince(start) * 1000),
                error: ""
            ))

        default:
            printJSON(StatusOutput(ok: false, authorized: false, note: "Unknown command: \(cmd)"))
        }
    }
}
