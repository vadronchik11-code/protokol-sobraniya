import tempfile
import tracemalloc
import unittest
import wave
from pathlib import Path
import numpy as np
from app.wav_io import tuning_window

class TuningWindowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_long_raw_window_bounded_and_accurate(self):
        p = self.root / 'long.pcm'
        with p.open('wb') as f:
            f.truncate(16000 * 2 * 3600)
            f.seek(30*16000*2)
            f.write(b'\x00\x40')
        tracemalloc.start()
        try:
            a = tuning_window(p)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(len(a), 30 * 16000)
        self.assertEqual(a[0], 0.5)
        self.assertEqual(a[-1], 0.0)
        self.assertLess(peak, 5*1024**2)

    def test_wave_boundary_and_stereo(self):
        p=self.root/'stereo.wav'
        frames=np.zeros((16000*60,2),dtype='<i2')
        frames[16000*30]=[16384,0]
        with wave.open(str(p),'wb') as w:
            w.setparams((2,2,16000,0,'NONE','not compressed'))
            w.writeframes(frames.tobytes())
        a=tuning_window(p)
        self.assertEqual(a.size,16000*30)
        self.assertEqual(a[0],0.25)

    def test_short_tracks(self):
        p=self.root/'short.pcm'
        with p.open('wb') as f: f.truncate(16000*60*2-2)
        self.assertIsNone(tuning_window(p))
        p=self.root/'short.wav'
        with wave.open(str(p),'wb') as w:
            w.setparams((1,2,16000,0,'NONE','not compressed'))
        self.assertIsNone(tuning_window(p))
