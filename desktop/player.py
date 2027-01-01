"""Stem playback through sounddevice. The playhead is frames written minus the reported output latency."""
from __future__ import annotations

import ctypes
import logging
import os
import threading

import numpy as np

import config

log = logging.getLogger("dotsengine.player")


class _LazySoundDevice:
    """Lazy proxy for sounddevice so importing player does not call Pa_Initialize()."""

    def __init__(self) -> None:
        self._mod = None
        self._lock = threading.Lock()

    def is_loaded(self) -> bool:
        return self._mod is not None

    def _load(self):
        mod = self._mod
        if mod is None:
            with self._lock:
                if self._mod is None:
                    import sounddevice as _sd
                    self._mod = _sd
                mod = self._mod
        return mod

    def __getattr__(self, name: str):
        return getattr(self._load(), name)


sd = _LazySoundDevice()

_backend_lock = threading.RLock()
_backend_refs = 0


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


_CLSID_MM_DEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_IMM_DEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
_CLSCTX_ALL = 0x17
_COINIT_APARTMENTTHREADED = 0x2
_E_RENDER = 0
_E_CONSOLE = 0
_E_MULTIMEDIA = 1


def _com_release(ptr: ctypes.c_void_p) -> None:
    if not ptr.value:
        return
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
    release(ptr)


def default_output_endpoint_id() -> str | None:
    """Return the Windows default audio render endpoint ID, or None if unavailable."""
    if os.name != "nt":
        return None
    hr_init = -1
    ole32 = None
    enum_ptr = ctypes.c_void_p()
    dev_ptr = ctypes.c_void_p()
    id_ptr = ctypes.c_void_p()
    try:
        ole32 = ctypes.oledll.ole32
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None
        ole32.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(_GUID)]
        ole32.CLSIDFromString.restype = ctypes.c_long
        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(_GUID),
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        ole32.CoCreateInstance.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoTaskMemFree.restype = None

        hr_init = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)

        clsid = _GUID()
        iid = _GUID()
        if ole32.CLSIDFromString(_CLSID_MM_DEVICE_ENUMERATOR, ctypes.byref(clsid)) != 0:
            return None
        if ole32.CLSIDFromString(_IID_IMM_DEVICE_ENUMERATOR, ctypes.byref(iid)) != 0:
            return None

        hr = ole32.CoCreateInstance(
            ctypes.byref(clsid),
            None,
            _CLSCTX_ALL,
            ctypes.byref(iid),
            ctypes.byref(enum_ptr),
        )
        if hr != 0 or not enum_ptr.value:
            return None

        enum_vtbl = ctypes.cast(enum_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        get_default = ctypes.WINFUNCTYPE(
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_void_p),
        )(enum_vtbl[4])

        hr = get_default(enum_ptr, _E_RENDER, _E_MULTIMEDIA, ctypes.byref(dev_ptr))
        if hr != 0 or not dev_ptr.value:
            dev_ptr = ctypes.c_void_p()
            hr = get_default(enum_ptr, _E_RENDER, _E_CONSOLE, ctypes.byref(dev_ptr))
            if hr != 0 or not dev_ptr.value:
                return None

        dev_vtbl = ctypes.cast(dev_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        get_id = ctypes.WINFUNCTYPE(
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        )(dev_vtbl[5])

        hr = get_id(dev_ptr, ctypes.byref(id_ptr))
        if hr != 0 or not id_ptr.value:
            return None
        return ctypes.wstring_at(id_ptr.value)
    except Exception:
        return None
    finally:
        if id_ptr.value and ole32 is not None:
            try:
                ole32.CoTaskMemFree(id_ptr)
            except Exception:
                pass
        if dev_ptr.value:
            try:
                _com_release(dev_ptr)
            except Exception:
                pass
        if enum_ptr.value:
            try:
                _com_release(enum_ptr)
            except Exception:
                pass
        if hr_init in (0, 1) and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass


def _terminate_portaudio_locked(sd_mod=None) -> None:
    mod = sd_mod if sd_mod is not None else (sd._load() if sd.is_loaded() else None)
    if mod is None:
        return
    if isinstance(getattr(mod, "_initialized", None), int) and callable(getattr(mod, "_terminate", None)):
        while getattr(mod, "_initialized", 0) > 0:
            mod._terminate()


def _initialize_portaudio_locked(sd_mod=None) -> None:
    mod = sd_mod if sd_mod is not None else sd._load()
    if (
        isinstance(getattr(mod, "_initialized", None), int)
        and getattr(mod, "_initialized", 1) <= 0
        and callable(getattr(mod, "_initialize", None))
    ):
        mod._initialize()


def acquire_audio_backend(sd_mod=None) -> None:
    """Initialize PortAudio if needed and increment the active stream reference count."""
    global _backend_refs
    with _backend_lock:
        _initialize_portaudio_locked(sd_mod)
        _backend_refs += 1


def release_audio_backend(sd_mod=None) -> None:
    """Decrement the active stream reference count and terminate PortAudio when idle."""
    global _backend_refs
    with _backend_lock:
        _backend_refs = max(0, _backend_refs - 1)
        if _backend_refs == 0:
            try:
                _terminate_portaudio_locked(sd_mod)
            except Exception as exc:
                log.warning("portaudio terminate failed: %s", exc)


def refresh_audio_backend() -> None:
    """Reinitialize PortAudio so it picks up Windows device changes."""
    with _backend_lock:
        mod = sd._load()
        terminate = getattr(mod, "_terminate", None)
        initialize = getattr(mod, "_initialize", None)
        if callable(terminate) and callable(initialize):
            if isinstance(getattr(mod, "_initialized", None), int):
                while getattr(mod, "_initialized", 0) > 0:
                    terminate()
                initialize()
            else:
                terminate()
                initialize()


def _ramp(buf: np.ndarray, current: float, target: float, sr: int) -> float:
    """Fill buf with a click-free gain ramp and return the gain at its end."""
    ramp_n = max(1, int(config.GAIN_RAMP_MS * sr / 1000.0))
    if current == target:
        buf.fill(current)
        return float(target)
    step = (target - current) / ramp_n
    m = min(buf.shape[0], ramp_n)
    np.add(current, step * np.arange(1, m + 1, dtype=np.float32), out=buf[:m])
    if m < buf.shape[0]:
        buf[m:].fill(target)
        return float(target)
    return float(current + step * m)


class Player:
    def __init__(self, stereo_stems, sr, device=None):
        self._stems = list(stereo_stems)
        if not self._stems:
            raise ValueError("at least one stem is required")
        self._n = min(s.shape[0] for s in self._stems)
        self.sr = int(sr)
        self.device = device
        self._pos = 0
        self._playing = False
        self._ended = False
        self._volume = config.VOLUME_DEFAULT
        self._gains = [1.0] * len(self._stems)
        self._gain_cur = [1.0] * len(self._stems)
        self._gain_buf = np.zeros(config.AUDIO_BLOCKSIZE, np.float32)
        self._lock = threading.Lock()
        self._seek_gen = 0
        self._seek_pending = False
        self._resume_after_reopen = False
        self._tmp = np.zeros((config.AUDIO_BLOCKSIZE, 2), np.float32)
        self.underflows = 0
        self._stream = None
        self._backend_held = False

    @property
    def wants_audio(self) -> bool:
        with self._lock:
            return bool(self._playing or self._resume_after_reopen)

    def _open_stream(self) -> None:
        acquire_audio_backend()
        stream = None
        try:
            stream = sd.OutputStream(
                samplerate=self.sr,
                blocksize=config.AUDIO_BLOCKSIZE,
                channels=2,
                dtype="float32",
                latency=config.AUDIO_LATENCY,
                device=self.device,
                callback=self._callback,
            )
            stream.start()
        except Exception:
            if stream is not None:
                try:
                    stream.abort()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
            release_audio_backend()
            raise
        with self._lock:
            self._stream = stream
            self._backend_held = True
        log.info("audio output opened: %d Hz, %d stems, latency %.1f ms",
                 self.sr, len(self._stems), stream.latency * 1000)

    def _close_stream(self) -> None:
        with self._lock:
            stream = self._stream
            self._stream = None
            held = self._backend_held
            self._backend_held = False
        if stream is not None:
            try:
                stream.abort()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
        if held:
            release_audio_backend()

    @property
    def num_stems(self) -> int:
        return len(self._stems)

    @property
    def length(self) -> int:
        return self._n

    @property
    def gains(self) -> list[float]:
        with self._lock:
            return list(self._gains)

    @property
    def volume(self) -> float:
        with self._lock:
            return float(self._volume)

    def is_stream_active(self) -> bool:
        with self._lock:
            stream = self._stream
        if stream is None:
            return False
        try:
            return bool(getattr(stream, "active", True))
        except Exception:
            return False

    def _callback(self, outdata, frames, time_info, status):
        outdata.fill(0.0)
        with self._lock:
            if status:
                self.underflows += 1
            if not self._playing:
                return
            pos = self._pos
            gen = self._seek_gen
            volume = self._volume
            gains = list(self._gains)
            gain_cur = list(self._gain_cur)
            self._seek_pending = False

        end = min(pos + frames, self._n)
        n = end - pos
        if n > 0:
            if self._tmp.shape[0] < n:
                self._tmp = np.zeros((n, 2), np.float32)
            if self._gain_buf.shape[0] < n:
                self._gain_buf = np.zeros(n, np.float32)
            out = outdata[:n]
            tmp = self._tmp[:n]
            gain_buf = self._gain_buf[:n]
            for i, stem in enumerate(self._stems):
                target = gains[i]
                current = gain_cur[i]
                if current == 0.0 and target == 0.0:
                    continue
                if current == target:
                    np.multiply(stem[pos:end], current, out=tmp)
                else:
                    gain_cur[i] = _ramp(gain_buf, current, target, self.sr)
                    np.multiply(stem[pos:end], gain_buf[:, np.newaxis], out=tmp)
                np.add(out, tmp, out=out)
            np.multiply(out, volume, out=out)
            np.clip(out, -1.0, 1.0, out=out)

        with self._lock:
            if self._playing:
                self._gain_cur = gain_cur
            if self._seek_gen == gen:
                self._pos = end
                if end >= self._n:
                    self._playing = False
                    self._ended = True

    @property
    def playing(self) -> bool:
        with self._lock:
            return self._playing

    def play(self) -> None:
        with self._lock:
            if self._pos >= self._n:
                self._pos = 0
                self._seek_gen += 1
            self._seek_pending = False
            self._ended = False
            self._resume_after_reopen = False
            self._gain_cur = list(self._gains)
            stream = self._stream
        need_open = stream is None or not self.is_stream_active()
        if not need_open:
            with self._lock:
                self._playing = True
            return
        if stream is not None:
            self._close_stream()
        try:
            self._open_stream()
        except Exception:
            with self._lock:
                self._playing = False
            raise
        with self._lock:
            self._playing = True

    def pause(self) -> None:
        pos = self.position()
        with self._lock:
            if self._playing and not self._seek_pending:
                self._pos = pos
                self._seek_gen += 1
            self._playing = False
            self._seek_pending = False
            self._resume_after_reopen = False
            self._gain_cur = list(self._gains)
        self._close_stream()

    def toggle(self) -> None:
        if self.playing:
            self.pause()
        else:
            self.play()

    def seek(self, frame: int) -> None:
        target = max(0, min(int(frame), self._n))
        with self._lock:
            self._pos = target
            self._seek_gen += 1
            self._seek_pending = self._playing
            self._ended = False

    def position(self) -> int:
        """Frame the listener hears now. Paused: the last written frame."""
        with self._lock:
            pos = self._pos
            playing = self._playing
            seek_pending = self._seek_pending
            stream = self._stream
        if not playing or seek_pending or stream is None:
            return pos
        try:
            latency_s = float(stream.latency)
        except Exception:
            latency_s = 0.0
        latency_frames = int(latency_s * self.sr)
        return max(0, pos - latency_frames)

    def consume_ended(self) -> bool:
        with self._lock:
            ended = self._ended
            self._ended = False
            should_close = ended and not self._playing and self._stream is not None
        if should_close:
            self._close_stream()
        return ended

    def release_if_idle(self) -> None:
        with self._lock:
            should_close = (
                not self._playing
                and not self._resume_after_reopen
                and self._stream is not None
            )
        if should_close:
            self._close_stream()

    def set_gains(self, gains) -> None:
        values = [float(g) for g in gains]
        if len(values) != len(self._stems):
            raise ValueError(f"expected {len(self._stems)} gains, got {len(values)}")
        with self._lock:
            self._gains = values
            if not self._playing:
                self._gain_cur = list(values)

    def set_volume(self, volume: float) -> None:
        with self._lock:
            self._volume = float(volume)

    def close(self) -> None:
        with self._lock:
            self._playing = False
            self._seek_pending = False
        self._close_stream()

    def reopen(self, device=None, refresh: bool = True) -> None:
        pos = self.position()
        with self._lock:
            was_playing = self._playing or self._resume_after_reopen
            gains = list(self._gains)
            volume = self._volume
            self._resume_after_reopen = was_playing
        self.close()
        with self._lock:
            self._pos = pos
            self._seek_gen += 1
            self._seek_pending = False
            self._volume = volume
            self._gains = list(gains)
            self._gain_cur = list(gains)
            self._ended = False
        if device is not None:
            self.device = device
        if not was_playing:
            if refresh and sd.is_loaded():
                with _backend_lock:
                    if _backend_refs == 0:
                        _terminate_portaudio_locked()
            return
        if refresh:
            refresh_audio_backend()
        self._open_stream()
        with self._lock:
            self._playing = self._resume_after_reopen
            self._resume_after_reopen = False
