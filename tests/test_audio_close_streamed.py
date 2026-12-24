"""Offline regression: only silent/generated in-memory test buffers, no devices."""
import tempfile
import tracemalloc
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from app import session_audio as sa

class AudioCloseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wav = Path(self.tmp.name) / "channel.wav"
        self.s = sa.ChannelAudio(self.wav)
        self.addCleanup(lambda: self.s._f and self.s._f.close())

    def test_roundtrip(self):
        data = bytes(range(128))*6145
        self.s._f.write(data)
        self.assertEqual(self.wav, self.s.close())
        with wave.open(str(self.wav), "rb") as r:
            self.assertEqual(r.getparams()[:4], (1, 2, 16000, len(data)//2))
            self.assertEqual(r.readframes(r.getnframes()), data)
        self.assertFalse(self.s.pcm_path.exists())
        self.assertEqual(self.s.close(), self.wav)

    def test_empty(self):
        self.s.close()
        with wave.open(str(self.wav), "rb") as r:
            self.assertEqual(r.getnframes(), 0)

    def test_failed_publish_preserves_pcm(self):
        data=b'\x11\x00'*7
        self.s._f.write(data)
        with patch.object(sa.os, 'replace', side_effect=OSError("test")):
            saved=self.s.close()
        self.assertEqual(saved, self.s.pcm_path)
        self.assertEqual(saved.read_bytes(), data)
        self.assertEqual(self.s.close(), saved)
        self.assertFalse(self.wav.exists())
        self.assertEqual(list(self.wav.parent.glob("*.tmp")), [])

    def test_partial_frame_preserved_not_indexed_as_wav(self):
        self.s._f.write(b'\x00')
        self.assertEqual(self.s.close(), self.s.pcm_path)
        self.assertFalse(self.wav.exists())

    def test_bounded_python_heap(self):
        self.s._f.truncate(16 * 1024**2)
        tracemalloc.start()
        try:
            self.s.close()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 2*1024**2)
        self.assertEqual(self.wav.stat().st_size,16*1024**2+44)

if __name__=="__main__":
    unittest.main()
