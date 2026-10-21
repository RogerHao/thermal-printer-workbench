// SPDX-License-Identifier: GPL-3.0-or-later
import Foundation
import IOBluetooth
import CoreBluetooth

func emit(_ fields: [String: Any]) {
    var event = fields
    event["time"] = ISO8601DateFormatter().string(from: Date())
    let data = try! JSONSerialization.data(withJSONObject: event, options: [.sortedKeys])
    FileHandle.standardOutput.write(data + Data([10]))
}
final class Scanner: NSObject, IOBluetoothDeviceInquiryDelegate, CBCentralManagerDelegate {
    var inquiry: IOBluetoothDeviceInquiry!
    var central: CBCentralManager!
    var classicDone = false
    var devices: [String: IOBluetoothDevice] = [:]
    var bleSeen = Set<UUID>()
    func start() {
        central = CBCentralManager(delegate: self, queue: .main, options: [CBCentralManagerOptionShowPowerAlertKey: false])
        inquiry = IOBluetoothDeviceInquiry(delegate: self)
        inquiry.inquiryLength = 12
        inquiry.updateNewDeviceNames = true
        emit(["event": "classic_start", "result": inquiry.start()])
    }
    func deviceInquiryDeviceFound(_ sender: IOBluetoothDeviceInquiry!, device: IOBluetoothDevice!) {
        guard let device else { return }
        let address = device.addressString ?? "unknown"
        devices[address] = device
        emit(["event": "classic_found", "address": address, "name": device.name ?? "", "paired": device.isPaired()])
    }
    func deviceInquiryDeviceNameUpdated(_ sender: IOBluetoothDeviceInquiry!, device: IOBluetoothDevice!, devicesRemaining: UInt32) {
        emit(["event": "classic_name", "address": device.addressString ?? "", "name": device.name ?? ""])
    }
    func deviceInquiryComplete(_ sender: IOBluetoothDeviceInquiry!, error: IOReturn, aborted: Bool) {
        classicDone = true
        emit(["event": "classic_complete", "result": error, "aborted": aborted, "count": devices.count])
    }
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        emit(["event": "ble_state", "state": central.state.rawValue, "authorization": CBManager.authorization.rawValue])
        if central.state == .poweredOn { central.scanForPeripherals(withServices: nil, options: [CBCentralManagerScanOptionAllowDuplicatesKey: false]) }
    }
    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral, advertisementData: [String: Any], rssi RSSI: NSNumber) {
        guard bleSeen.insert(peripheral.identifier).inserted else { return }
        let services = (advertisementData[CBAdvertisementDataServiceUUIDsKey] as? [CBUUID] ?? []).map(\.uuidString)
        emit(["event": "ble_found", "id": peripheral.identifier.uuidString, "name": advertisementData[CBAdvertisementDataLocalNameKey] as? String ?? peripheral.name ?? "", "rssi": RSSI, "services": services])
    }
}
let scanner = Scanner()
scanner.start()
let deadline = Date().addingTimeInterval(40)
while Date() < deadline { RunLoop.current.run(until: Date().addingTimeInterval(0.1)) }
scanner.central.stopScan()
if !scanner.classicDone { scanner.inquiry.stop() }
emit(["event": "scan_done", "classic_completed": scanner.classicDone])
