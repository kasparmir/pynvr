"""
Object detection using EfficientDet-Lite2 (TFLite model).

Runtime priority (first available wins):
  1. ai-edge-litert  — pip install ai-edge-litert   (ARM64 Linux, Termux proot-distro)
  2. tflite-runtime  — pip install tflite-runtime   (legacy x86/ARM)
  3. mediapipe       — pip install mediapipe         (x86_64 / macOS)

All three backends use the same .tflite model file (~7 MB, auto-downloaded on first use).
"""

import asyncio
import concurrent.futures
import io
import logging
import threading
import urllib.request
from pathlib import Path

from PIL import Image

log = logging.getLogger(__name__)

# COCO 80-class compact indices (0-indexed): used by the raw TFLite path
_PERSON_IDX = 0
_ANIMAL_IDXS = frozenset({14, 15, 16, 17, 18, 19, 20, 21, 22, 23})
# bird=14 cat=15 dog=16 horse=17 sheep=18 cow=19 elephant=20 bear=21 zebra=22 giraffe=23

# MediaPipe category name strings: used by the mediapipe path
_PERSON_LABEL = "person"
_ANIMAL_LABELS = frozenset({
    "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe",
})

_CONF = 0.40
_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "object_detector/efficientdet_lite2/float32/1/efficientdet_lite2.tflite"
)
_MODEL_PATH = Path(__file__).parent.parent.parent / "data" / "efficientdet_lite2.tflite"

# Single worker — TFLite interpreter is not thread-safe
_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="detector")

# Shared state (written once inside _init_lock)
_backend: str | None = None   # "litert" | "mediapipe"
_interpreter = None            # TFLite Interpreter instance
_input_idx: int | None = None
_out_scores_idx: int | None = None
_out_classes_idx: int | None = None
_out_count_idx: int | None = None
_mp_detector = None            # MediaPipe ObjectDetector instance
_available: bool | None = None
_init_lock = threading.Lock()


def _ensure_model() -> bool:
    if _MODEL_PATH.exists():
        return True
    _MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        log.info("ObjectDetector: downloading EfficientDet-Lite2 model (~7 MB)…")
        urllib.request.urlretrieve(_MODEL_URL, _MODEL_PATH)
        log.info("ObjectDetector: model saved to %s", _MODEL_PATH)
        return True
    except Exception as exc:
        log.error("ObjectDetector: model download failed: %s", exc)
        if _MODEL_PATH.exists():
            _MODEL_PATH.unlink()
        return False


def _try_load_litert() -> bool:
    """Try ai-edge-litert, then tflite-runtime."""
    global _interpreter, _input_idx, _out_scores_idx, _out_classes_idx, _out_count_idx, _backend
    try:
        try:
            from ai_edge_litert.interpreter import Interpreter
            _rt_name = "ai-edge-litert"
        except ImportError:
            from tflite_runtime.interpreter import Interpreter
            _rt_name = "tflite-runtime"

        if not _ensure_model():
            return False

        interp = Interpreter(model_path=str(_MODEL_PATH))
        interp.allocate_tensors()

        in_details = interp.get_input_details()
        out_details = interp.get_output_details()

        # Identify output tensors by name; fall back to positional order.
        # Standard TFLite Detection PostProcess order: boxes, classes, scores, count.
        scores_idx = classes_idx = count_idx = None
        for d in out_details:
            n = d["name"].lower()
            if "score" in n:
                scores_idx = d["index"]
            elif "class" in n or "categor" in n:
                classes_idx = d["index"]
            elif "num" in n or "count" in n or "number" in n:
                count_idx = d["index"]

        if scores_idx is None or classes_idx is None:
            idxs = [d["index"] for d in out_details]
            if len(idxs) >= 3:
                # boxes=0, classes=1, scores=2, count=3 (standard PostProcess order)
                classes_idx = idxs[1]
                scores_idx = idxs[2]
                count_idx = idxs[3] if len(idxs) >= 4 else None

        # Warm-up
        import numpy as np
        h, w = in_details[0]["shape"][1], in_details[0]["shape"][2]
        interp.set_tensor(in_details[0]["index"], np.zeros((1, h, w, 3), dtype=np.uint8))
        interp.invoke()

        _interpreter = interp
        _input_idx = in_details[0]["index"]
        _out_scores_idx = scores_idx
        _out_classes_idx = classes_idx
        _out_count_idx = count_idx
        _backend = "litert"
        log.info("ObjectDetector: EfficientDet-Lite2 ready via %s (conf=%.2f)", _rt_name, _CONF)
        return True
    except ImportError:
        return False
    except Exception as exc:
        log.warning("ObjectDetector: TFLite runtime load failed: %s", exc)
        return False


def _try_load_mediapipe() -> bool:
    global _mp_detector, _backend
    try:
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision as mp_vision

        if not _ensure_model():
            return False

        options = mp_vision.ObjectDetectorOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(_MODEL_PATH)),
            score_threshold=_CONF,
            max_results=20,
        )
        _mp_detector = mp_vision.ObjectDetector.create_from_options(options)

        import numpy as np
        dummy = np.zeros((64, 64, 3), dtype=np.uint8)
        _mp_detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=dummy))

        _backend = "mediapipe"
        log.info("ObjectDetector: EfficientDet-Lite2 ready via MediaPipe (conf=%.2f)", _CONF)
        return True
    except ImportError:
        return False
    except Exception as exc:
        log.warning("ObjectDetector: MediaPipe load failed: %s", exc)
        return False


def _load_model() -> bool:
    global _available
    if _available is not None:
        return bool(_available)
    with _init_lock:
        if _available is not None:
            return bool(_available)
        ok = _try_load_litert() or _try_load_mediapipe()
        if not ok:
            log.warning(
                "ObjectDetector: no inference runtime found — detection disabled. "
                "Install: pip install ai-edge-litert  OR  pip install mediapipe"
            )
        _available = ok
    return bool(_available)


def _run_litert(jpeg_bytes: bytes, detect_person: bool, detect_animal: bool) -> dict[str, bool]:
    import numpy as np
    img = Image.open(io.BytesIO(jpeg_bytes)).convert("RGB")
    shape = _interpreter.get_input_details()[0]["shape"]
    img = img.resize((shape[2], shape[1]), Image.BILINEAR)
    _interpreter.set_tensor(_input_idx, np.array(img, dtype=np.uint8)[np.newaxis])
    _interpreter.invoke()

    scores = _interpreter.get_tensor(_out_scores_idx)[0]
    classes = _interpreter.get_tensor(_out_classes_idx)[0]
    count = len(scores)
    if _out_count_idx is not None:
        count = min(int(_interpreter.get_tensor(_out_count_idx)[0]), count)

    person = False
    animal = False
    for i in range(count):
        if scores[i] < _CONF:
            continue
        cls = int(round(float(classes[i])))
        if detect_person and cls == _PERSON_IDX:
            person = True
        if detect_animal and cls in _ANIMAL_IDXS:
            animal = True
        if person and animal:
            break
    return {"person": person, "animal": animal}


def _run_mediapipe(jpeg_bytes: bytes, detect_person: bool, detect_animal: bool) -> dict[str, bool]:
    import mediapipe as mp
    import numpy as np
    img = Image.open(io.BytesIO(jpeg_bytes)).convert("RGB")
    arr = np.asarray(img, dtype=np.uint8)
    result = _mp_detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=arr))
    person = False
    animal = False
    for det in result.detections:
        for cat in det.categories:
            name = (cat.category_name or "").lower().strip()
            if detect_person and name == _PERSON_LABEL:
                person = True
            if detect_animal and name in _ANIMAL_LABELS:
                animal = True
        if person and animal:
            break
    return {"person": person, "animal": animal}


def _run(jpeg_bytes: bytes, detect_person: bool, detect_animal: bool) -> dict[str, bool]:
    if not _load_model():
        return {"person": False, "animal": False}
    if _backend == "litert":
        return _run_litert(jpeg_bytes, detect_person, detect_animal)
    return _run_mediapipe(jpeg_bytes, detect_person, detect_animal)


class ObjectDetector:
    """Thin async wrapper; serialises calls through a single-worker executor."""

    @property
    def available(self) -> bool:
        return _load_model()

    async def detect(
        self,
        camera_id: str,
        jpeg_bytes: bytes,
        detect_person: bool,
        detect_animal: bool,
    ) -> dict[str, bool]:
        if not detect_person and not detect_animal:
            return {"person": False, "animal": False}
        loop = asyncio.get_running_loop()
        try:
            result = await loop.run_in_executor(
                _executor, _run, jpeg_bytes, detect_person, detect_animal
            )
        except Exception as exc:
            log.warning("ObjectDetector[%s] error: %s", camera_id, exc)
            return {"person": False, "animal": False}

        hits = [k for k, v in result.items() if v]
        if hits:
            log.info("ObjectDetector[%s] detected: %s", camera_id, ", ".join(hits))
        return result


object_detector = ObjectDetector()
