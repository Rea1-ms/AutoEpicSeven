"""Opt-in RapidOCR components with the installed pponnxcr 2.0 model data."""

from hashlib import sha256
from pathlib import Path
from threading import Lock
from time import perf_counter

import cv2
import numpy as np
from pponnxcr import utility
from pponnxcr.predict_system import TextSystem

# Match the v3 weights and alphabet used in the comparison. A missing local
# alphabet must fail here, before RapidOCR can look for a replacement.
_DIGESTS = {
    "Multilingual_PP-OCRv3_det_infer.onnx": "e7b534537811e9552ab7dce4ff7cde0a60c382d7d93dc4050869c96db62c9b40",
    "ch_PP-OCRv3_det_infer.onnx": "d572c1773fd00e72f2f2a4c6399513223c49d70f64bc8ccf52fc6cc500b2803c",
    "ch_PP-OCRv3_rec_infer.onnx": "92190be696c020699d393fb44bb70ad628edc5d77bf2852e2650c9f32410050f",
    "chinese_cht_PP-OCRv3_rec_infer.onnx": "47ffaac5ba05743dec168773a6bc4665caf1b8baa3adbedd165675e081d00c46",
    "chinese_cht_dict.txt": "5dd1f9bb8170abdc286928a93bb03ff216eb2dc129eafdbd9f30a56c2b2e75e8",
    "en_PP-OCRv3_det_infer.onnx": "b4752bec39a670f4a59dbbd064bcfdbed2f06606a82622538b5089e038f90575",
    "en_PP-OCRv3_rec_infer.onnx": "9b700486043993d4ac15e59270b69de3b7152b6225d035c86fd29aa23c84693c",
    "en_dict.txt": "2fb8ad3fec175210aeaeb9719780b8a7e3ae90e63f71cb4846da7a8246c71b49",
    "japan_PP-OCRv3_rec_infer.onnx": "6e2c9364b793c10cd3b31ab6fcd861743627bbf48b1910656a1192e8766ad4d5",
    "japan_dict.txt": "f41449e545362b003bb97bf8c022fea7c99fa9f61948117f707e267c0850a92f",
    "ppocr_keys_v1.txt": "28b2362ad4ab2dc38769aa72feb535e3a9ddb3fd2a7585a05920e6393b1dc7f7"
}


def _resource(name):
    path = Path(utility.__file__).parent / 'model' / name
    if sha256(path.read_bytes()).hexdigest() != _DIGESTS[name]:
        raise ValueError(f'Unexpected OCR resource: {name}')
    return str(path)


class _Detector:
    def __init__(self, detector):
        self.detector = detector
        self.box_thresh = 0.6
        self.unclip_ratio = 1.6
        self._fixed = detector.session.session.get_inputs()[0].shape[-2:] == [960, 960]
        self._lock = Lock()

    def __call__(self, image, unclip_ratio=None, box_thresh=None):
        start = perf_counter()
        # The multilingual v3 detector expects a fixed-size input. Restore
        # coordinates to the original panel and discard padding-only boxes.
        if self._fixed:
            height, width = image.shape[:2]
            ratio = min(1.0, 960 / max(height, width))
            if ratio < 1:
                image = cv2.resize(image, (round(width * ratio), round(height * ratio)))
            image = cv2.copyMakeBorder(image, 0, 960 - image.shape[0], 0, 960 - image.shape[1], cv2.BORDER_CONSTANT)
        with self._lock:
            post = self.detector.postprocess_op
            previous = post.box_thresh, post.unclip_ratio
            try:
                post.box_thresh = self.box_thresh if box_thresh is None else box_thresh
                post.unclip_ratio = self.unclip_ratio if unclip_ratio is None else unclip_ratio
                boxes = self.detector(image).boxes
            finally:
                post.box_thresh, post.unclip_ratio = previous
        if boxes is None:
            boxes = []
        elif self._fixed:
            boxes = np.clip(np.rint(boxes / ratio), 0, [width - 1, height - 1])
            boxes = [q for q in boxes if min(np.linalg.norm(q[i] - q[0]) for i in (1, 3)) >= 4]
        return np.asarray(boxes, dtype=np.float32), perf_counter() - start


class _Recognizer:
    def __init__(self, recognizer):
        self.recognizer = recognizer
        keys = recognizer.postprocess_op.character
        count = recognizer.session.session.get_outputs()[0].shape[-1]
        # English, Japanese and traditional Chinese have a second trailing
        # space class. Keep every existing character at its original index.
        if len(keys) + 1 == count:
            keys.append(' ')
        if len(keys) != count:
            raise ValueError('OCR alphabet does not match model output')

    def __call__(self, images):
        from rapidocr.ch_ppocr_rec import TextRecInput

        if not images:
            return [], 0.0
        start = perf_counter()
        result = self.recognizer(TextRecInput(img=images, return_word_box=False))
        return list(zip(result.txts, map(np.float32, result.scores), strict=True)), perf_counter() - start


class RapidTextSystem(TextSystem):
    """Use existing crop, ordering and result contracts without starting legacy inference."""

    def __init__(self, lang):
        from rapidocr import RapidOCR
        from rapidocr.ch_ppocr_det import TextDetector
        from rapidocr.ch_ppocr_rec import TextRecognizer

        files = utility.LANG[lang]
        cfg = RapidOCR(params={
            'EngineConfig.onnxruntime.intra_op_num_threads': 1,
            'EngineConfig.onnxruntime.inter_op_num_threads': 1,
            'EngineConfig.onnxruntime.enable_cpu_mem_arena': True,
            'Global.use_cls': False,
            'Global.use_preprocess_img': False,
            'Global.use_vertical_padding': False,
            'Rec.rec_batch_num': 1,
            'Det.limit_type': 'max',
            'Det.limit_side_len': 960,
            'Det.box_thresh': 0.6,
            'Det.unclip_ratio': 1.6,
            'Det.mean': [0.485, 0.456, 0.406],
            'Det.std': [0.229, 0.224, 0.225],
            'Det.model_path': _resource(files['det']),
            'Rec.model_path': _resource(files['rec']),
            'Rec.rec_keys_path': _resource(files['dict']),
            'Rec.rec_img_shape': [3, 48, 1],
        }).cfg
        for part in (cfg.Det, cfg.Rec):
            part.engine_cfg = cfg.EngineConfig.onnxruntime
            part.model_root_dir = str(Path(utility.__file__).parent / 'model')
        cfg.Rec.font_path = None
        self.use_angle_cls = False
        self.text_detector = _Detector(TextDetector(cfg.Det))
        self.text_recognizer = _Recognizer(TextRecognizer(cfg.Rec))
