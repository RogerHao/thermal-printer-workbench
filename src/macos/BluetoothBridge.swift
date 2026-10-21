// SPDX-License-Identifier: GPL-3.0-or-later
// Project-local JSONL bridge to Apple's public Classic Bluetooth APIs.
import Foundation
import IOBluetooth

func emit(_ fields: [String: Any]) {
    var event = fields
    event["time"] = ISO8601DateFormatter().string(from: Date())
    guard let data = try? JSONSerialization.data(withJSONObject: event, options: [.sortedKeys]) else { return }
    FileHandle.standardOutput.write(data + Data([10]))
}
func fail(_ message: String, _ status: IOReturn? = nil) -> Never {
    var event: [String: Any] = ["event": "error", "message": message]
    if let status { event["status"] = status }
    emit(event)
    exit(1)
}
func decodeHex(_ hex: String) -> Data? {
    guard hex.count % 2 == 0, hex.count <= 131070 else { return nil }
    var data = Data()
    var cursor = hex.startIndex
    while cursor < hex.endIndex {
        let end = hex.index(cursor, offsetBy: 2)
        guard let byte = UInt8(hex[cursor..<end], radix: 16) else { return nil }
        data.append(byte)
        cursor = end
    }
    return data
}
final class Bridge: NSObject, IOBluetoothDeviceAsyncCallbacks, IOBluetoothRFCOMMChannelDelegate {
    let device: IOBluetoothDevice
    let probeOnly: Bool
    let requestedChannel: BluetoothRFCOMMChannelID?
    var channel: IOBluetoothRFCOMMChannel?
    var ready = false
    var deadline = Date().addingTimeInterval(30)
    init(address: String, probeOnly: Bool, requestedChannel: BluetoothRFCOMMChannelID?) {
        guard let device = IOBluetoothDevice(addressString: address) else { fail("Invalid Bluetooth address") }
        self.device = device
        self.probeOnly = probeOnly
        self.requestedChannel = requestedChannel
    }
    func start() {
        emit(["event": "device", "address": device.addressString ?? "", "name": device.name ?? "", "paired": device.isPaired()])
        let status = device.openConnection(self, withPageTimeout: 8192, authenticationRequired: false)
        emit(["event": "baseband_start", "status": status])
        if status != kIOReturnSuccess { fail("Cannot start baseband connection", status) }
    }
    func sdpQueryComplete(_ device: IOBluetoothDevice!, status: IOReturn) {
        guard status == kIOReturnSuccess else { fail("SDP query failed", status) }
        let services = (device.services as? [IOBluetoothSDPServiceRecord] ?? []).filter { $0.matchesUUID16(0x1101) }
        for item in services {
            var candidate: BluetoothRFCOMMChannelID = 0
            let result = item.getRFCOMMChannelID(&candidate)
            emit(["event": "sdp_candidate", "service_name": item.getServiceName() ?? "", "channel": candidate, "status": result])
        }
        // Paperang advertises both SerialPort and WeChat under SPP. Never pick
        // whichever record happens to be returned first by the macOS cache.
        let serial = services.filter { ($0.getServiceName() ?? "").lowercased().replacingOccurrences(of: " ", with: "") == "serialport" }
        let requested = services.filter {
            var value: BluetoothRFCOMMChannelID = 0
            return $0.getRFCOMMChannelID(&value) == kIOReturnSuccess && value == requestedChannel
        }
        let selected = requestedChannel != nil ? requested.first : (serial.count == 1 ? serial.first : (services.count == 1 ? services.first : nil))
        guard let service = selected else { fail("SPP service is missing or ambiguous; use a previously verified --channel") }
        var channelID: BluetoothRFCOMMChannelID = 0
        let result = service.getRFCOMMChannelID(&channelID)
        guard result == kIOReturnSuccess, channelID > 0 else { fail("No RFCOMM channel in SPP service", result) }
        emit(["event": "sdp", "service_uuid": "1101", "service_name": service.getServiceName() ?? "", "channel": channelID, "name": device.name ?? ""])
        let openStatus = device.openRFCOMMChannelAsync(&channel, withChannelID: channelID, delegate: self)
        if openStatus != kIOReturnSuccess { fail("Cannot open RFCOMM channel", openStatus) }
    }
    func remoteNameRequestComplete(_ device: IOBluetoothDevice!, status: IOReturn) {
        emit(["event": "remote_name", "status": status, "name": device?.name ?? ""])
    }
    func connectionComplete(_ device: IOBluetoothDevice!, status: IOReturn) {
        emit(["event": "baseband", "status": status])
        guard status == kIOReturnSuccess else { fail("Baseband connection failed", status) }
        let queryStatus = device.performSDPQuery(self)
        emit(["event": "sdp_start", "status": queryStatus])
        if queryStatus != kIOReturnSuccess { fail("Cannot start SDP query", queryStatus) }
    }
    func rfcommChannelOpenComplete(_ rfcommChannel: IOBluetoothRFCOMMChannel!, status: IOReturn) {
        guard status == kIOReturnSuccess else { fail("RFCOMM open failed", status) }
        channel = rfcommChannel
        ready = true
        deadline = Date().addingTimeInterval(60)
        emit(["event": "ready", "mtu": rfcommChannel.getMTU(), "name": device.name ?? "", "paired": device.isPaired()])
        if probeOnly { close() }
    }
    func rfcommChannelData(_ rfcommChannel: IOBluetoothRFCOMMChannel!, data pointer: UnsafeMutableRawPointer!, length: Int) {
        let data = Data(bytes: pointer, count: length)
        emit(["event": "rx", "hex": data.map { String(format: "%02x", $0) }.joined()])
    }
    func rfcommChannelClosed(_ rfcommChannel: IOBluetoothRFCOMMChannel!) { fail("Peer closed RFCOMM channel") }
    func command(_ line: String) {
        deadline = Date().addingTimeInterval(60)
        guard let data = line.data(using: .utf8), let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { fail("Invalid JSON command") }
        if object["op"] as? String == "close" { close() }
        guard ready, let channel, channel.isOpen() else { fail("Channel is not open") }
        guard object["op"] as? String == "write", let hex = object["hex"] as? String, let bytes = decodeHex(hex), !bytes.isEmpty else { fail("Expected nonempty hexadecimal write") }
        let mtu = max(1, Int(channel.getMTU()))
        var offset = 0
        while offset < bytes.count {
            var fragment = Array(bytes[offset..<min(offset + mtu, bytes.count)])
            let length = fragment.count
            let result = fragment.withUnsafeMutableBytes { channel.writeSync($0.baseAddress, length: UInt16(length)) }
            guard result == kIOReturnSuccess else { fail("RFCOMM write failed; do not automatically replay", result) }
            offset += length
        }
        emit(["event": "tx", "id": object["id"] ?? NSNull(), "bytes": bytes.count, "hex": hex])
    }
    func close() -> Never {
        if let channel { channel.setDelegate(nil); _ = channel.close() }
        emit(["event": "closed"])
        exit(0)
    }
}
guard CommandLine.arguments.count >= 2 else { fail("Usage: BluetoothBridge ADDRESS [--probe] [--channel NUMBER]") }
var requestedChannel: BluetoothRFCOMMChannelID?
if let index = CommandLine.arguments.firstIndex(of: "--channel") {
    guard CommandLine.arguments.count > index + 1, let value = UInt8(CommandLine.arguments[index + 1]), (1...30).contains(value) else { fail("Invalid RFCOMM channel") }
    requestedChannel = value
}
let bridge = Bridge(address: CommandLine.arguments[1], probeOnly: CommandLine.arguments.contains("--probe"), requestedChannel: requestedChannel)
bridge.start()
if !bridge.probeOnly {
    Thread.detachNewThread {
        while let line = readLine() { DispatchQueue.main.async { bridge.command(line) } }
        DispatchQueue.main.async { bridge.close() }
    }
}
while Date() < bridge.deadline { RunLoop.current.run(until: Date().addingTimeInterval(0.05)) }
fail("Bluetooth operation or idle deadline exceeded")
