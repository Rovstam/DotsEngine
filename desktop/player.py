"""Stem playback through sounddevice. The playhead is frames written minus the reported output latency."""
import logging

import numpy as np
import sounddevice as sd

import config

log = logging.getLogger("dotsengine.player")


class Player:
    def __init__(self, stereo_stems, sr):
        self._stems = list(stereo_stems)
        self._n = min(s.shape[0] for s in self._stems)
        self.sr = int(sr)
        self._pos = 0
        self._playing = False
        self._ended = False
        self._volume = config.VOLUME_DEFAULT
        self._gains = [1.0] * len(self._stems)
        self._tmp = np.zeros((config.AUDIO_BLOCKSIZE, 2), np.float32)
        self.underflows = 0
        self._stream = sd.OutputStream(samplerate=self.sr, blocksize=config.AUDIO_BLOCKSIZE,
                                       channels=2, dtype="float32", latency=config.AUDIO_LATENCY,
                                       callback=self._callback)
        self._stream.start()
        log.info("audio output opened: %d Hz, latency %.1f ms", self.sr, self._stream.latency * 1000)

    @property
    def length(self):
        return self._n

    def _callback(self, outdata, frames, time_info, status):
        if status:
            self.underflows += 1
        outdata.fill(0.0)
        if not self._playing:
            return
        pos = self._pos
        end = min(pos + frames, self._n)
        n = end - pos
        if n > 0:
            if self._tmp.shape[0] < n:
                self._tmp = np.zeros((n, 2), np.float32)
            out = outdata[:n]
            tmp = self._tmp[:n]
            for stem, gain in zip(self._stems, self._gains):
                if gain == 0.0:
                    continue
                np.multiply(stem[pos:end], gain, out=tmp)
                np.add(out, tmp, out=out)
            np.multiply(out, self._volume, out=out)
        self._pos = end
        if end >= self._n:
            self._playing = False
            self._ended = True

    @property
    def playing(self):
        return self._playing

    def play(self):
        if self._pos >= self._n:
            self._pos = 0
        self._ended = False
        self._playing = True

    def pause(self):
        self._playing = False

    def toggle(self):
        if self._playing:
            self.pause()
        else:
            self.play()

    def seek(self, frame):
        self._pos = max(0, min(int(frame), self._n))
        self._ended = False

    def position(self):
        """Frame the listener hears now. Paused: the last written frame."""
        pos = self._pos
        if not self._playing:
            return pos
        latency_frames = int(self._stream.latency * self.sr)
        return max(0, pos - latency_frames)

    def consume_ended(self):
        ended = self._ended
        self._ended = False
        return ended

    def set_gains(self, gains):
        self._gains = [float(g) for g in gains]

    def set_volume(self, volume):
        self._volume = float(volume)

    def close(self):
        self._playing = False
        self._stream.abort()
        self._stream.close()
