"""Windows audio endpoints: find a paired Bluetooth speaker, reconnect it, switch the default output.

Reconnecting uses the same call as the Connect button in Windows Sound settings
(KSPROPERTY_ONESHOT_RECONNECT on the speaker's Bluetooth audio filter), so no admin rights are needed.
"""
import ctypes
import logging
import threading
import time
from ctypes import POINTER, Structure, byref, c_float, c_uint, c_ulong, c_ushort, c_void_p, sizeof
from ctypes.wintypes import BOOL, DWORD, LPCWSTR, LPWSTR, UINT

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

log = logging.getLogger("freddy.audio")

E_RENDER = 0
DEVICE_STATE_ACTIVE, DEVICE_STATE_DISABLED, DEVICE_STATE_NOTPRESENT, DEVICE_STATE_UNPLUGGED = 1, 2, 4, 8
STATE_NAMES = {1: "connected", 2: "disabled", 4: "not present", 8: "disconnected"}
CLSCTX_ALL = 23
STGM_READ = 0

CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
CLSID_PolicyConfigClient = GUID("{870af99c-171d-4f9e-af0d-e63df40c2bc9}")
KSPROPSETID_BtAudio = GUID("{7FA06C40-B8F6-4C7E-8556-E8C33A12E54D}")
KSPROPERTY_ONESHOT_RECONNECT = 0
KSPROPERTY_TYPE_GET = 1


class PROPERTYKEY(Structure):
    _fields_ = [("fmtid", GUID), ("pid", DWORD)]


class PROPVARIANT(Structure):
    _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort),
                ("val", c_void_p), ("val2", c_void_p)]


PKEY_Device_FriendlyName = PROPERTYKEY(GUID("{a45c254e-df1c-4efd-8020-67d146a850e0}"), 14)


class KSPROPERTY(Structure):
    _fields_ = [("Set", GUID), ("Id", c_ulong), ("Flags", c_ulong)]


class IPropertyStore(IUnknown):
    _iid_ = GUID("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(DWORD), "cProps")),
        COMMETHOD([], HRESULT, "GetAt", (["in"], DWORD, "iProp"), (["out"], POINTER(PROPERTYKEY), "pkey")),
        COMMETHOD([], HRESULT, "GetValue", (["in"], POINTER(PROPERTYKEY), "key"), (["in"], POINTER(PROPVARIANT), "pv")),
    ]


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "dwClsCtx"),
                  (["in"], c_void_p, "pActivationParams"), (["out"], POINTER(POINTER(IUnknown)), "ppInterface")),
        COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], DWORD, "stgmAccess"),
                  (["out"], POINTER(POINTER(IPropertyStore)), "ppProperties")),
        COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(LPWSTR), "ppstrId")),
        COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(DWORD), "pdwState")),
    ]


class IMMDeviceCollection(IUnknown):
    _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(UINT), "pcDevices")),
        COMMETHOD([], HRESULT, "Item", (["in"], UINT, "nDevice"), (["out"], POINTER(POINTER(IMMDevice)), "ppDevice")),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_uint, "dataFlow"), (["in"], DWORD, "dwStateMask"),
                  (["out"], POINTER(POINTER(IMMDeviceCollection)), "ppDevices")),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_uint, "dataFlow"), (["in"], c_uint, "role"),
                  (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
        COMMETHOD([], HRESULT, "GetDevice", (["in"], LPCWSTR, "pwstrId"), (["out"], POINTER(POINTER(IMMDevice)), "ppDevice")),
    ]


class IConnector(IUnknown):
    _iid_ = GUID("{9c2c4058-23f5-41de-877a-df3af236a09e}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetType", (["out"], POINTER(c_uint), "pType")),
        COMMETHOD([], HRESULT, "GetDataFlow", (["out"], POINTER(c_uint), "pFlow")),
        COMMETHOD([], HRESULT, "ConnectTo", (["in"], c_void_p, "pConnectTo")),
        COMMETHOD([], HRESULT, "Disconnect"),
        COMMETHOD([], HRESULT, "IsConnected", (["out"], POINTER(ctypes.c_int), "pbConnected")),
        COMMETHOD([], HRESULT, "GetConnectedTo", (["out"], POINTER(c_void_p), "ppConTo")),
        COMMETHOD([], HRESULT, "GetConnectorIdConnectedTo", (["out"], POINTER(LPWSTR), "ppwstrConnectorId")),
        COMMETHOD([], HRESULT, "GetDeviceIdConnectedTo", (["out"], POINTER(LPWSTR), "ppwstrDeviceId")),
    ]


class IDeviceTopology(IUnknown):
    _iid_ = GUID("{2A07407E-6497-4A18-9787-32F79BD0D98F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetConnectorCount", (["out"], POINTER(UINT), "pCount")),
        COMMETHOD([], HRESULT, "GetConnector", (["in"], UINT, "nIndex"), (["out"], POINTER(POINTER(IConnector)), "ppConnector")),
    ]


class IKsControl(IUnknown):
    _iid_ = GUID("{28F54685-06FD-11D2-B27A-00A0C9223196}")
    _methods_ = [
        COMMETHOD([], HRESULT, "KsProperty", (["in"], POINTER(KSPROPERTY), "Property"), (["in"], c_ulong, "PropertyLength"),
                  (["in"], c_void_p, "PropertyData"), (["in"], c_ulong, "DataLength"), (["out"], POINTER(c_ulong), "BytesReturned")),
    ]


class IPolicyConfig(IUnknown):
    _iid_ = GUID("{f8679f50-850a-41cf-9c72-430f290290c8}")
    _methods_ = [COMMETHOD([], HRESULT, n) for n in (
        "GetMixFormat", "GetDeviceFormat", "ResetDeviceFormat", "SetDeviceFormat", "GetProcessingPeriod",
        "SetProcessingPeriod", "GetShareMode", "SetShareMode", "GetPropertyValue", "SetPropertyValue")] + [
        COMMETHOD([], HRESULT, "SetDefaultEndpoint", (["in"], LPCWSTR, "wszDeviceId"), (["in"], c_uint, "eRole")),
    ]


_tls = threading.local()


class IAudioEndpointVolume(IUnknown):
    _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _methods_ = [
        COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_void_p, "pNotify")),
        COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_void_p, "pNotify")),
        COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(UINT), "pnChannelCount")),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float, "fLevelDB"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "fLevel"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float), "pfLevelDB")),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float), "pfLevel")),
        COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], UINT, "n"), (["in"], c_float, "f"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], UINT, "n"), (["in"], c_float, "f"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], UINT, "n"), (["out"], POINTER(c_float), "pf")),
        COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], UINT, "n"), (["out"], POINTER(c_float), "pf")),
        COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL, "bMute"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(BOOL), "pbMute")),
    ]


def _com():
    if not getattr(_tls, "init", False):
        try:
            comtypes.CoInitialize()
        except OSError:
            pass                      # already initialised in another mode on this thread
        _tls.init = True
    return comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, CLSCTX_ALL)


def _name(device):
    store = device.OpenPropertyStore(STGM_READ)
    pv = PROPVARIANT()
    store.GetValue(byref(PKEY_Device_FriendlyName), byref(pv))
    name = ctypes.wstring_at(pv.val) if pv.vt == 31 and pv.val else ""   # VT_LPWSTR
    ctypes.windll.ole32.PropVariantClear(byref(pv))
    return name


def list_outputs():
    """All output endpoints, connected or not: [{"id", "name", "state"}]."""
    enum = _com()
    coll = enum.EnumAudioEndpoints(E_RENDER, DEVICE_STATE_ACTIVE | DEVICE_STATE_UNPLUGGED | DEVICE_STATE_NOTPRESENT)
    out = []
    for i in range(coll.GetCount()):
        dev = coll.Item(i)
        try:
            out.append({"id": dev.GetId(), "name": _name(dev), "state": dev.GetState()})
        except Exception as e:
            log.debug("skip endpoint %s: %s", i, e)
    return out


def find_speaker(name):
    """The speaker's stereo (A2DP) endpoint whose name mentions `name`; prefers a connected one."""
    if not name:
        return None
    hits = [d for d in list_outputs() if name.lower() in d["name"].lower() and "hands-free" not in d["name"].lower()]
    hits.sort(key=lambda d: (d["state"] != DEVICE_STATE_ACTIVE, len(d["name"])))
    return hits[0] if hits else None


def speaker_status(name):
    d = find_speaker(name)
    if not d:
        return {"found": False, "connected": False, "name": name, "state": "not paired"}
    return {"found": True, "connected": d["state"] == DEVICE_STATE_ACTIVE, "name": d["name"],
            "state": STATE_NAMES.get(d["state"], str(d["state"]))}


def reconnect(name):
    """Ask Windows to connect the paired Bluetooth speaker. Returns True if the request was sent."""
    d = find_speaker(name)
    if not d:
        log.warning("speaker %r is not paired with this PC", name)
        return False
    if d["state"] == DEVICE_STATE_ACTIVE:
        return True
    enum = _com()
    try:
        endpoint = enum.GetDevice(d["id"])
        topo = endpoint.Activate(byref(IDeviceTopology._iid_), CLSCTX_ALL, None).QueryInterface(IDeviceTopology)
        filter_id = topo.GetConnector(0).GetDeviceIdConnectedTo()
        ks = enum.GetDevice(filter_id).Activate(byref(IKsControl._iid_), CLSCTX_ALL, None).QueryInterface(IKsControl)
        prop = KSPROPERTY(KSPROPSETID_BtAudio, KSPROPERTY_ONESHOT_RECONNECT, KSPROPERTY_TYPE_GET)
        ks.KsProperty(byref(prop), sizeof(prop), None, 0)
        log.info("asked Windows to connect %s", d["name"])
        return True
    except Exception as e:
        log.warning("reconnect of %s failed: %s", d["name"], e)
        return False


def wait_connected(name, seconds=12):
    end = time.time() + seconds
    while time.time() < end:
        d = find_speaker(name)
        if d and d["state"] == DEVICE_STATE_ACTIVE:
            return d
        time.sleep(1)
    return None


def get_default_output():
    enum = _com()
    try:
        dev = enum.GetDefaultAudioEndpoint(E_RENDER, 0)
        return {"id": dev.GetId(), "name": _name(dev)}
    except Exception:
        return None


def set_default_output(device_id):
    _com()
    policy = comtypes.CoCreateInstance(CLSID_PolicyConfigClient, IPolicyConfig, CLSCTX_ALL)
    for role in (0, 1, 2):            # console, multimedia, communications
        policy.SetDefaultEndpoint(device_id, role)


def _endpoint_volume(device_id=None):
    enum = _com()
    dev = enum.GetDevice(device_id) if device_id else enum.GetDefaultAudioEndpoint(E_RENDER, 0)
    return dev.Activate(byref(IAudioEndpointVolume._iid_), CLSCTX_ALL, None).QueryInterface(IAudioEndpointVolume)


def get_volume(device_id=None):
    """(percent 0-100, muted) of an output; the default one when no id is given."""
    ev = _endpoint_volume(device_id)
    return round(ev.GetMasterVolumeLevelScalar() * 100), bool(ev.GetMute())


def set_volume(device_id=None, percent=None, mute=None):
    ev = _endpoint_volume(device_id)
    if percent is not None:
        ev.SetMasterVolumeLevelScalar(max(0.0, min(1.0, percent / 100)), None)
    if mute is not None:
        ev.SetMute(bool(mute), None)


def ensure_audible(device_id, floor):
    """Unmute an output and lift it to at least `floor` percent (for spoken lines like good night)."""
    level, muted = get_volume(device_id)
    if muted or level < floor:
        set_volume(device_id, max(level, floor), mute=False)
        log.info("volume %d%%%s -> %d%% so Freddy can be heard", level, " (muted)" if muted else "", max(level, floor))


# ---- Bluetooth level -------------------------------------------------------------------------------------------
# When a speaker drops off, Windows sometimes removes its audio endpoint entirely ("not present"); the reconnect above
# then has nothing to talk to. Turning the paired device's Audio Sink service off and on again makes Windows connect
# it, the same as the Connect button in Bluetooth settings. Needs no admin rights.
class _SYSTEMTIME(Structure):
    _fields_ = [(n, c_ushort) for n in ("y", "mo", "dow", "d", "h", "mi", "s", "ms")]


class BLUETOOTH_DEVICE_INFO(Structure):
    _fields_ = [("dwSize", DWORD), ("Address", ctypes.c_ulonglong), ("ulClassofDevice", c_ulong),
                ("fConnected", BOOL), ("fRemembered", BOOL), ("fAuthenticated", BOOL),
                ("stLastSeen", _SYSTEMTIME), ("stLastUsed", _SYSTEMTIME), ("szName", ctypes.c_wchar * 248)]


class BLUETOOTH_DEVICE_SEARCH_PARAMS(Structure):
    _fields_ = [("dwSize", DWORD), ("fReturnAuthenticated", BOOL), ("fReturnRemembered", BOOL),
                ("fReturnUnknown", BOOL), ("fReturnConnected", BOOL), ("fIssueInquiry", BOOL),
                ("cTimeoutMultiplier", ctypes.c_ubyte), ("hRadio", ctypes.c_void_p)]


AUDIO_SINK = GUID("{0000110B-0000-1000-8000-00805F9B34FB}")


def _bt():
    bt = ctypes.WinDLL("bthprops.cpl")
    bt.BluetoothFindFirstDevice.restype = ctypes.c_void_p
    bt.BluetoothFindFirstDevice.argtypes = [POINTER(BLUETOOTH_DEVICE_SEARCH_PARAMS), POINTER(BLUETOOTH_DEVICE_INFO)]
    bt.BluetoothFindNextDevice.argtypes = [ctypes.c_void_p, POINTER(BLUETOOTH_DEVICE_INFO)]
    bt.BluetoothFindDeviceClose.argtypes = [ctypes.c_void_p]
    bt.BluetoothSetServiceState.argtypes = [ctypes.c_void_p, POINTER(BLUETOOTH_DEVICE_INFO), POINTER(GUID), DWORD]
    bt.BluetoothSetServiceState.restype = DWORD
    return bt


def bt_devices():
    """Paired Bluetooth devices: [{"name", "address", "connected", "info"}]. Reads only; no radio search."""
    bt, out = _bt(), []
    params = BLUETOOTH_DEVICE_SEARCH_PARAMS(sizeof(BLUETOOTH_DEVICE_SEARCH_PARAMS), True, True, False, True, False, 0, None)
    info = BLUETOOTH_DEVICE_INFO(); info.dwSize = sizeof(BLUETOOTH_DEVICE_INFO)
    h = bt.BluetoothFindFirstDevice(byref(params), byref(info))
    if not h:
        return out
    try:
        while True:
            copy = BLUETOOTH_DEVICE_INFO.from_buffer_copy(info)
            out.append({"name": info.szName, "address": f"{info.Address:012X}", "connected": bool(info.fConnected),
                        "info": copy})
            info = BLUETOOTH_DEVICE_INFO(); info.dwSize = sizeof(BLUETOOTH_DEVICE_INFO)
            if not bt.BluetoothFindNextDevice(h, byref(info)):
                break
    finally:
        bt.BluetoothFindDeviceClose(h)
    return out


def bt_connect(name):
    """Make Windows connect a paired Bluetooth speaker by its Bluetooth name (e.g. "SoundRum"). True if asked."""
    want = name.lower().replace("speakers (", "").rstrip(")")
    dev = next((d for d in bt_devices() if want in d["name"].lower()), None)
    if not dev:
        log.warning("no paired Bluetooth device named %r", name)
        return False
    if dev["connected"]:
        return True
    bt, info = _bt(), dev["info"]
    off = bt.BluetoothSetServiceState(None, byref(info), byref(AUDIO_SINK), 0)
    on = bt.BluetoothSetServiceState(None, byref(info), byref(AUDIO_SINK), 1)
    log.info("asked Bluetooth to connect %s (service off %s, on %s)", dev["name"], off, on)
    return on == 0


_RADIO_PS = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Wait-Op($op, [Type]$t) { $k = $m.MakeGenericMethod($t).Invoke($null, @($op)); $k.Wait(-1) | Out-Null; $k.Result }
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
$want = '__WANT__'
if ($want -ne '') { Wait-Op ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null }
$r = Wait-Op ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]) | Where-Object { $_.Kind -eq 'Bluetooth' } | Select-Object -First 1
if (-not $r) { 'none'; return }
if ($want -ne '') { Wait-Op ($r.SetStateAsync([Windows.Devices.Radios.RadioState]::$want)) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null }
$r.State
"""


def bt_radio(state=None):
    """The laptop's Bluetooth switch: returns "On", "Off" or "none"; pass "On" or "Off" to flip it first."""
    import subprocess
    script = _RADIO_PS.replace("__WANT__", state or "")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                         text=True, timeout=40, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return (out.strip().splitlines() or ["none"])[-1].strip()


def connect_speaker(name, wait=12, radio=True):
    """The speaker's endpoint once it is connected, else None. Tries, in order: already connected; switch Bluetooth on
    if it is off (remembered in bt_switched_on, so the caller can switch it off again); Windows' reconnect on the
    audio endpoint; turning the device's Audio Sink service off and on at the Bluetooth level."""
    global bt_switched_on
    st = speaker_status(name)
    if not st["found"]:
        return None
    if st["connected"]:
        return find_speaker(name)
    if radio:
        try:
            if bt_radio() == "Off":
                now = bt_radio("On")
                log.info("Bluetooth was off; switched it on for %s (now %s)", name, now)
                bt_switched_on = now == "On"
                d = wait_connected(name, 10)       # Windows reconnects known speakers by itself after this
                if d:
                    return d
        except Exception as e:
            log.warning("could not read or switch Bluetooth: %s", e)
    if speaker_status(name)["state"] == "disconnected":
        reconnect(name)
        d = wait_connected(name, wait)
        if d:
            return d
    try:
        if bt_connect(name):
            return wait_connected(name, wait)
    except Exception as e:
        log.warning("Bluetooth connect of %s failed: %s", name, e)
    return None


bt_switched_on = False      # set when connect_speaker turned Bluetooth on; restore_bt() turns it off again


def restore_bt():
    global bt_switched_on
    if bt_switched_on:
        bt_switched_on = False
        try:
            log.info("switching Bluetooth back off: %s", bt_radio("Off"))
        except Exception as e:
            log.warning("could not switch Bluetooth off again: %s", e)
