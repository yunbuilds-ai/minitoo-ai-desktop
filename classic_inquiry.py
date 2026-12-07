"""Enumerate nearby Windows Bluetooth Classic devices without pairing."""
import ctypes as c
from ctypes import wintypes as w


class Search(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("authenticated", w.BOOL), ("remembered", w.BOOL),
        ("unknown", w.BOOL), ("connected", w.BOOL), ("inquiry", w.BOOL),
        ("timeout_multiplier", c.c_ubyte), ("radio", w.HANDLE),
    ]


class SystemTime(c.Structure):
    _fields_ = [(key, w.WORD) for key in
                ("year", "month", "day_of_week", "day", "hour", "minute", "second", "millisecond")]


class Device(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("address", c.c_uint64), ("device_class", w.ULONG),
        ("connected", w.BOOL), ("remembered", w.BOOL), ("authenticated", w.BOOL),
        ("last_seen", SystemTime), ("last_used", SystemTime), ("name", w.WCHAR * 248),
    ]


def discover_devices():
    api = c.WinDLL("bthprops.cpl", use_last_error=True)
    api.BluetoothFindFirstDevice.argtypes = (c.POINTER(Search), c.POINTER(Device))
    api.BluetoothFindFirstDevice.restype = w.HANDLE
    api.BluetoothFindNextDevice.argtypes = (w.HANDLE, c.POINTER(Device))
    api.BluetoothFindNextDevice.restype = w.BOOL
    api.BluetoothFindDeviceClose.argtypes = (w.HANDLE,)
    api.BluetoothFindDeviceClose.restype = w.BOOL

    search = Search(c.sizeof(Search), 1, 1, 0, 1, 0, 0, None)
    device = Device()
    device.size = c.sizeof(device)
    handle = api.BluetoothFindFirstDevice(c.byref(search), c.byref(device))
    devices = []
    if handle:
        try:
            while True:
                if "minitoo" in device.name.casefold() and "audio" in device.name.casefold():
                    devices.append({
                        "name": device.name, "address": f"{device.address:012X}",
                        "connected": bool(device.connected), "paired": bool(device.authenticated),
                    })
                if not api.BluetoothFindNextDevice(handle, c.byref(device)):
                    break
        finally:
            api.BluetoothFindDeviceClose(handle)
    return devices
