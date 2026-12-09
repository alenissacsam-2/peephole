"""Idle tick, power, keep-awake, lock, mutex, autostart."""

import ctypes
import winreg
from ctypes import wintypes

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_u32 = ctypes.WinDLL("user32", use_last_error=True)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ERROR_ALREADY_EXISTS = 183
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_VALUE = "Peephole"


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


_u32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
_u32.GetLastInputInfo.restype = wintypes.BOOL
_u32.LockWorkStation.argtypes = []
_u32.LockWorkStation.restype = wintypes.BOOL
_k32.GetTickCount.argtypes = []
_k32.GetTickCount.restype = wintypes.DWORD
_k32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(_SYSTEM_POWER_STATUS)]
_k32.GetSystemPowerStatus.restype = wintypes.BOOL
_k32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
_k32.SetThreadExecutionState.restype = wintypes.DWORD
_k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_k32.CreateMutexW.restype = wintypes.HANDLE
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.CloseHandle.restype = wintypes.BOOL


def last_input_tick() -> int:
    """Tick (ms, GetTickCount clock) of the last user input."""
    info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO))
    if not _u32.GetLastInputInfo(ctypes.byref(info)):
        return int(_k32.GetTickCount())
    return int(info.dwTime)


def _power() -> _SYSTEM_POWER_STATUS | None:
    s = _SYSTEM_POWER_STATUS()
    return s if _k32.GetSystemPowerStatus(ctypes.byref(s)) else None


def on_ac_power() -> bool | None:
    s = _power()
    return None if s is None or s.ACLineStatus not in (0, 1) else bool(s.ACLineStatus)


def battery_percent() -> int | None:
    s = _power()
    return None if s is None or s.BatteryLifePercent > 100 else int(s.BatteryLifePercent)


def keep_awake(on: bool) -> None:
    _k32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED if on else ES_CONTINUOUS)


def lock_workstation() -> bool:
    return bool(_u32.LockWorkStation())


def single_instance(name: str = "Local\\PeepholeSingleton") -> object | None:
    """Return the mutex handle (keep it referenced), or None if another instance holds it."""
    ctypes.set_last_error(0)
    handle = _k32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        _k32.CloseHandle(handle)
        return None
    return handle


def set_autostart(enabled: bool, command: str) -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
        if enabled:
            winreg.SetValueEx(k, _RUN_VALUE, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(k, _RUN_VALUE)
            except FileNotFoundError:
                pass


def autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            winreg.QueryValueEx(k, _RUN_VALUE)
        return True
    except FileNotFoundError:
        return False
