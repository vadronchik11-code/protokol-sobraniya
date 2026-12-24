"""Run offline with unittest; no recording or playback device is opened."""
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace as NS

from app.speaker_preview import clip_tracks, representatives, RATE, MAX_SECONDS


def turn(label="A", start=0, end=2, source=None, text="A complete example"):
    return NS(speaker=label, start=start, end=end, source=source, text=text)


class ClipTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.stem = Path(work.name) / "meeting"

    def path(self, suffix):
        return self.stem.with_name(self.stem.name + suffix)

    def test_selects_exact_representative_timing(self):
        short, good = turn(end=.1), turn(start=4,end=8)
        self.assertIs(representatives([short, good])["A"], good)

    def test_nan_empty_and_backwards_ignored(self):
        self.assertFalse(representatives([turn(start=float("nan")), turn(end=-1), turn(text=" ")]))

    def test_known_track_and_precise_bounds(self):
        # Numeric indices stand for frames; they are never sent to an output.
        with wave.open(str(self.path("_я.wav")), "wb") as w:
            w.setparams((1,2,RATE,0,"NONE","not compressed"))
            w.writeframes(struct.pack("<8h",10,20,30,40,50,60,70,80))
        self.path("_собеседники.pcm").write_bytes(struct.pack("<8h", *range(8)))
        me, them = clip_tracks(self.stem, turn(start=2/RATE,end=5/RATE,source="loopback"))
        self.assertEqual(list(me), [])
        self.assertEqual(list(them), [2,3,4])
        me, them = clip_tracks(self.stem, turn(start=2/RATE,end=5/RATE,source="mic"))
        self.assertEqual(list(me), [30,40,50])
        self.assertEqual(list(them), [])
        me, them = clip_tracks(self.stem, turn(start=2/RATE,end=5/RATE))
        self.assertEqual((len(me),len(them)), (3,3))

    def test_never_substitutes_wrong_channel(self):
        self.path("_я.pcm").write_bytes(bytes(20))
        with self.assertRaises(ValueError):
            clip_tracks(self.stem, turn(source="loopback"))

    def test_clip_cap_truncated_pcm_and_eof(self):
        self.path("_я.pcm").write_bytes(bytes((MAX_SECONDS+1)*RATE*2+1))
        me, _ = clip_tracks(self.stem, turn(end=60,source="mic"))
        self.assertEqual(len(me), MAX_SECONDS*RATE)
        with self.assertRaises(ValueError):
            clip_tracks(self.stem, turn(start=65,end=70,source="mic"))


if __name__ == "__main__":
    unittest.main()
