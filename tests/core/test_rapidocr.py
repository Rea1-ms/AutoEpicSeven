"""The optional backend must be explicit and preserve the local OCR entry points."""

import importlib.util
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from module.ocr import rapid_adapter
from module.ocr.models import OCR_MODEL, OcrModel, TextSystem
from module.ocr.ocr import Ocr, OcrWhiteLetterOnComplexBackground
from tests.support.equipment_reroll import load_sample


class RapidOcrTests(unittest.TestCase):
    def test_default_and_missing_dependency(self):
        with patch.dict(sys.modules, {'rapidocr': None}):
            self.assertIsInstance(OCR_MODEL.get_by_lang('cn'), TextSystem)
            optional = OcrModel(backend='rapidocr')
            with self.assertRaises(ModuleNotFoundError):
                optional.get_by_lang('cn')
            self.assertNotIn('zhs', vars(optional))
            with self.assertRaises(ValueError):
                OcrModel(backend='unknown')

    def test_restore_original_detector_after_enlarging_boxes(self):
        reader = OcrWhiteLetterOnComplexBackground(None, lang='cn', name='digits')
        reader.white_preprocess = False
        reader.min_box = (24, 26)
        detector = Mock(box_thresh=0.73)
        detector.return_value = (np.float32([[[12, 12], [18, 12], [18, 18], [12, 18]]]), 0)
        model = reader.model = SimpleNamespace(text_detector=detector)

        def detect(image):
            self.assertEqual(detector.box_thresh, 0.2)
            boxes, _ = model.text_detector(image)
            self.assertEqual(np.ptp(boxes[0], axis=0).tolist(), [24, 26])
            return []

        model.detect_and_ocr = detect
        for fault in (False, True, False):
            with self.subTest(fault=fault):
                detector.side_effect = RuntimeError('detector failed') if fault else None
                if fault:
                    with self.assertRaisesRegex(RuntimeError, 'detector failed'):
                        reader.detect_and_ocr(None, direct_ocr=True)
                else:
                    self.assertEqual(reader.detect_and_ocr(None, direct_ocr=True), [])
                self.assertIs(model.text_detector, detector)
                self.assertEqual(detector.box_thresh, 0.73)

    def test_same_weights_and_recovery(self):
        # This contract also runs on a regular installation without the optional package.
        image = load_sample('critical_damage')
        speed = image[241:269, 435:459]
        panel = image[112:395, 140:838]
        stock = OCR_MODEL.get_by_lang('cn')
        self.assertEqual(stock.ocr_single_line(speed)[0], '4')
        optional = OcrModel(backend='rapidocr')
        if importlib.util.find_spec('rapidocr') is None:
            with self.assertRaises(ModuleNotFoundError):
                optional.get_by_lang('cn')
            self.assertEqual(stock.ocr_single_line(speed)[0], '4')
            return

        with (
            patch.object(rapid_adapter, '_resource', side_effect=FileNotFoundError('missing model')),
            self.assertRaisesRegex(FileNotFoundError, 'missing model'),
        ):
            optional.get_by_lang('cn')
        reader = Ocr(None, lang='cn', name='speed')
        model = reader.model = optional.get_by_lang('cn')
        self.assertIs(model, optional.get_by_model('zhs'))
        self.assertIsNot(model, stock)
        self.assertEqual(reader.ocr_single_line(speed, direct_ocr=True), '4')
        lines = reader.ocr_multi_lines([speed, image[134:170, 204:297]])
        self.assertEqual([text for text, _ in lines], ['4', '效果命中'])
        self.assertTrue(all(0.9 <= score <= 1 for _, score in lines))
        with (
            patch.object(model.text_recognizer.recognizer.session, 'infer_argmax',
                         side_effect=RuntimeError('read failed')),
            self.assertRaisesRegex(RuntimeError, 'read failed'),
        ):
            reader.ocr_single_line(speed, direct_ocr=True)
        self.assertEqual(reader.ocr_single_line(speed, direct_ocr=True), '4')
        self.assertEqual(reader.ocr_multi_lines([]), [])

        def has_speed_value(results):
            return any(item.ocr_text == '4' and item.box[0] <= 308 <= item.box[2]
                       and item.box[1] <= 144 <= item.box[3] for item in results)

        # The fixed crop agrees. Record the known missed box on the same v3
        # panel so changing the default requires a separate accuracy decision.
        baseline = Ocr(None, lang='cn', name='stock')
        self.assertTrue(has_speed_value(baseline.detect_and_ocr(panel, direct_ocr=True)))
        before = reader.detect_and_ocr(panel, direct_ocr=True)
        self.assertIn('速度', [item.ocr_text for item in before])
        self.assertFalse(has_speed_value(before))

        white = OcrWhiteLetterOnComplexBackground(None, lang='cn', name='digits')
        white.white_preprocess = False
        white.min_box = (24, 26)
        white.model = model
        detector = model.text_detector
        post = detector.detector.postprocess_op
        with (
            patch.object(detector.detector, 'session', side_effect=RuntimeError('inference failed')),
            self.assertRaisesRegex(RuntimeError, 'inference failed'),
        ):
            white.detect_and_ocr(panel, direct_ocr=True)
        self.assertIs(model.text_detector, detector)
        self.assertEqual((detector.box_thresh, post.box_thresh), (0.6, 0.6))
        self.assertTrue(white.detect_and_ocr(panel, direct_ocr=True))
        self.assertIs(model.text_detector, detector)
        self.assertEqual((detector.box_thresh, post.box_thresh), (0.6, 0.6))
        after = reader.detect_and_ocr(panel, direct_ocr=True)
        self.assertEqual([(r.box, r.ocr_text, r.score) for r in before], [(r.box, r.ocr_text, r.score) for r in after])
        optional.resource_release()
        self.assertIsNot(optional.get_by_lang('cn'), model)
        self.assertIs(OCR_MODEL.get_by_lang('cn'), stock)
