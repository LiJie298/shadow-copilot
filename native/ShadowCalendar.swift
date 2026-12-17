import AppKit
import EventKit
import Foundation

/// Native macOS EventKit helper for Shadow Copilot (`ShadowCalendar.app`).
/// Packaged as an LSUIElement bundle with `NSCalendarsFullAccessUsageDescription`
/// so macOS TCC attributes permission cleanly to `io.shadowcopilot.Calendar`.

let store = EKEventStore()
let cliArgs = Array(CommandLine.arguments.dropFirst())
var outputFilePath: String? = nil

func printJSON(_ obj: Any) {
    if let data = try? JSONSerialization.data(withJSONObject: obj, options: [.prettyPrinted]),
       let str = String(data: data, encoding: .utf8) {
        if let path = outputFilePath {
            try? str.write(toFile: path, atomically: true, encoding: .utf8)
        } else {
            print(str)
        }
    }
}

func currentAuthStatus() -> String {
    let status = EKEventStore.authorizationStatus(for: .event)
    switch status {
    case .fullAccess: return "fullAccess"
    case .writeOnly: return "writeOnly"
    case .authorized: return "authorized"
    case .notDetermined: return "notDetermined"
    case .denied: return "denied"
    case .restricted: return "restricted"
    @unknown default: return "unknown"
    }
}

func requestAccessIfNeeded(interactive: Bool) -> (Bool, String) {
    let status = EKEventStore.authorizationStatus(for: .event)
    if status == .fullAccess || status == .authorized {
        return (true, "")
    }
    guard interactive else {
        return (false, "")
    }
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.accessory)
    NSApp.activate(ignoringOtherApps: true)

    var done = false
    var granted = false
    var errMsg = ""
    if #available(macOS 14.0, *) {
        store.requestFullAccessToEvents { ok, err in
            granted = ok
            errMsg = err?.localizedDescription ?? ""
            done = true
        }
    } else {
        store.requestAccess(to: .event) { ok, err in
            granted = ok
            errMsg = err?.localizedDescription ?? ""
            done = true
        }
    }
    let deadline = Date().addingTimeInterval(45)
    while !done && Date() < deadline {
        RunLoop.current.run(mode: .default, before: Date().addingTimeInterval(0.1))
    }
    return (granted, errMsg)
}

func parseISO(_ raw: String) -> Date? {
    let f1 = ISO8601DateFormatter()
    f1.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    if let d = f1.date(from: raw) { return d }
    let f2 = ISO8601DateFormatter()
    f2.formatOptions = [.withInternetDateTime]
    return f2.date(from: raw)
}

func resolveCalendar(preferredName: String?) -> EKCalendar? {
    let writable = store.calendars(for: .event).filter { $0.allowsContentModifications }
    if let name = preferredName, !name.isEmpty {
        if let exact = writable.first(where: { $0.title == name }) {
            return exact
        }
    }
    if let shadowCal = writable.first(where: { $0.title == "Shadow Copilot" }) {
        return shadowCal
    }
    if let def = store.defaultCalendarForNewEvents, def.allowsContentModifications {
        return def
    }
    return writable.first
}

func argValue(_ flag: String, in args: [String]) -> String? {
    guard let idx = args.firstIndex(of: flag), idx + 1 < args.count else { return nil }
    return args[idx + 1]
}

let args = cliArgs
outputFilePath = argValue("--out-file", in: args)
guard let cmd = args.first else {
    printJSON(["ok": false, "error": "usage: ShadowCalendar <status|authorize|list-calendars|upcoming|create|delete>"])
    exit(1)
}

switch cmd {
case "status":
    let st = currentAuthStatus()
    printJSON(["ok": true, "authorization": st, "ready": (st == "fullAccess" || st == "authorized")])

case "authorize":
    let (ok, errMsg) = requestAccessIfNeeded(interactive: true)
    printJSON(["ok": ok, "authorization": currentAuthStatus(), "error": errMsg])
    exit(ok ? 0 : 2)

case "list-calendars":
    guard requestAccessIfNeeded(interactive: false).0 else {
        printJSON([
            "ok": false,
            "error": "calendar_permission_required",
            "authorization": currentAuthStatus(),
            "hint": "Run `shadow-copilot calendar-auth` and click Allow once."
        ])
        exit(2)
    }
    let cals = store.calendars(for: .event).map { cal -> [String: Any] in
        [
            "id": cal.calendarIdentifier,
            "title": cal.title,
            "source": cal.source.title,
            "writable": cal.allowsContentModifications,
            "is_default": cal.calendarIdentifier == store.defaultCalendarForNewEvents?.calendarIdentifier
        ]
    }
    printJSON(["ok": true, "calendars": cals])

case "upcoming":
    guard requestAccessIfNeeded(interactive: false).0 else {
        printJSON(["ok": false, "error": "calendar_permission_required", "authorization": currentAuthStatus()])
        exit(2)
    }
    let hours = Double(argValue("--hours", in: args) ?? "48") ?? 48.0
    let start = Date()
    let end = start.addingTimeInterval(hours * 3600)
    let pred = store.predicateForEvents(withStart: start, end: end, calendars: nil)
    let iso = ISO8601DateFormatter()
    iso.timeZone = TimeZone.current
    let events = store.events(matching: pred).sorted { $0.startDate < $1.startDate }.prefix(30).map { ev -> [String: Any] in
        [
            "id": ev.eventIdentifier ?? "",
            "title": ev.title ?? "",
            "calendar": ev.calendar.title,
            "start": iso.string(from: ev.startDate),
            "end": iso.string(from: ev.endDate),
            "notes": ev.notes ?? ""
        ]
    }
    printJSON(["ok": true, "events": events])

case "create":
    guard requestAccessIfNeeded(interactive: false).0 else {
        printJSON([
            "ok": false,
            "error": "calendar_permission_required",
            "authorization": currentAuthStatus(),
            "hint": "Run `shadow-copilot calendar-auth` and click Allow once."
        ])
        exit(2)
    }
    guard let title = argValue("--title", in: args),
          let startStr = argValue("--start", in: args),
          let endStr = argValue("--end", in: args),
          let startDate = parseISO(startStr),
          let endDate = parseISO(endStr) else {
        printJSON(["ok": false, "error": "missing or invalid --title / --start / --end (ISO 8601 required)"])
        exit(1)
    }
    let notes = argValue("--notes", in: args) ?? ""
    let calName = argValue("--calendar", in: args)
    let alertMins = Double(argValue("--alert-minutes", in: args) ?? "15") ?? 15.0

    guard let targetCal = resolveCalendar(preferredName: calName) else {
        printJSON(["ok": false, "error": "no_writable_calendar_found"])
        exit(1)
    }

    // Deduplicate identical title at the same minute
    let checkPred = store.predicateForEvents(
        withStart: startDate.addingTimeInterval(-60),
        end: startDate.addingTimeInterval(60),
        calendars: [targetCal]
    )
    if let existing = store.events(matching: checkPred).first(where: { $0.title == title }) {
        printJSON([
            "ok": true,
            "deduplicated": true,
            "event_id": existing.eventIdentifier ?? "",
            "calendar": targetCal.title,
            "title": title
        ])
        exit(0)
    }

    let ev = EKEvent(eventStore: store)
    ev.calendar = targetCal
    ev.title = title
    ev.startDate = startDate
    ev.endDate = endDate
    ev.notes = notes
    if alertMins >= 0 {
        ev.addAlarm(EKAlarm(relativeOffset: -alertMins * 60))
    }

    do {
        try store.save(ev, span: .thisEvent, commit: true)
        printJSON([
            "ok": true,
            "deduplicated": false,
            "event_id": ev.eventIdentifier ?? "",
            "calendar": targetCal.title,
            "title": title,
            "start": startStr,
            "end": endStr,
            "alert_minutes_before": alertMins
        ])
    } catch {
        printJSON(["ok": false, "error": error.localizedDescription])
        exit(1)
    }

case "delete":
    guard requestAccessIfNeeded(interactive: false).0 else {
        printJSON(["ok": false, "error": "calendar_permission_required", "authorization": currentAuthStatus()])
        exit(2)
    }
    guard let eventID = argValue("--id", in: args) else {
        printJSON(["ok": false, "error": "missing --id"])
        exit(1)
    }
    guard let ev = store.event(withIdentifier: eventID) else {
        printJSON(["ok": false, "error": "event_not_found:\(eventID)"])
        exit(1)
    }
    do {
        try store.remove(ev, span: .thisEvent, commit: true)
        printJSON(["ok": true, "deleted_event_id": eventID])
    } catch {
        printJSON(["ok": false, "error": error.localizedDescription])
        exit(1)
    }

default:
    printJSON(["ok": false, "error": "unknown subcommand: \(cmd)"])
    exit(1)
}
