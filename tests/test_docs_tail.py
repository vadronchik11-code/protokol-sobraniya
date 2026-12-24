"""Offline unit tests for the recognizer → Google copy drain; no service calls."""
import unittest
from unittest.mock import Mock, patch
from app import recorder

class DrainTests(unittest.TestCase):
    def make_recorder(self):
        r = recorder.Recorder()
        r._doc_url = "mock-document"
        r._stop_evt.set()
        return r

    def test_slow_recognizer_emits_tail_after_capture_stops(self):
        r = self.make_recorder()
        producer = r._worker_thread = Mock()
        producer.is_alive.side_effect = [True, False]
        def finish(**kw):
            with r._doc_lock:
                r._doc_pending.append("last line")
        producer.join.side_effect = finish
        with patch.object(recorder.google_docs, "append_text") as append:
            r._doc_loop()
        producer.join.assert_called_once_with(timeout=recorder.DOC_FLUSH_SECONDS)
        append.assert_called_once_with("mock-document", "last line")
        self.assertEqual(r._doc_pending, [])

    def test_pending_batch_sent_once_if_already_done(self):
        r = self.make_recorder()
        r._doc_pending += ["first", "last"]
        r._worker_thread = Mock()
        r._worker_thread.is_alive.return_value = False
        with patch.object(recorder.google_docs, "append_text") as append:
            r._doc_loop()
        r._worker_thread.join.assert_not_called()
        append.assert_called_once_with("mock-document", "firstlast")

    def test_no_batch_or_worker_no_delivery(self):
        r = self.make_recorder()
        with patch.object(recorder.google_docs, "append_text") as append:
            r._doc_loop()
        append.assert_not_called()

if __name__=="__main__":
    unittest.main()
