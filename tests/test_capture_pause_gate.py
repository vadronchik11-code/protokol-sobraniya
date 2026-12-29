"""Pause gate must mask microphone samples before stateful resampling."""
import threading
import unittest
from types import SimpleNamespace
import numpy as np
from app.audio_capture import AudioStreamCapture

class FakeResampler:
    def __init__(self):
        self.inputs=[]
    def resample_chunk(self, samples):
        self.inputs.append(samples.copy())
        return samples.copy()

class CapturePauseGate(unittest.TestCase):
    def test_paused_pcm_never_enters_filter(self):
        p=SimpleNamespace(get_device_info_by_index=lambda _:{"maxInputChannels":1,"defaultSampleRate":16000})
        c=AudioStreamCapture(p,0,"synthetic")
        c._resampler=FakeResampler()
        gate=threading.Event()
        c.pause_event=gate
        samples=np.full(32,16384,dtype=np.int16).tobytes()
        gate.set()
        c._callback(samples,32,None,0)
        self.assertTrue(np.all(c._resampler.inputs[-1]==0))
        self.assertTrue(np.all(c.out_queue.get_nowait()==0))
        gate.clear()
        c._callback(samples,32,None,0)
        self.assertTrue(np.all(c._resampler.inputs[-1]>0))
        self.assertTrue(np.all(c.out_queue.get_nowait()>0))
        self.assertEqual(c.emitted,64)
        self.assertEqual(c.dropped,0)
