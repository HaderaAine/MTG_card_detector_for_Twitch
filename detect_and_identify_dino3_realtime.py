import os
import sys
import json
import time
from pathlib import Path

import numpy as np
import cv2
from PIL import Image
import onnxruntime as ort
import faiss

# ========= 閾値設定 =========
POSITION_THRESH = 5    # ピクセル単位の位置/サイズ差
EMB_THRESH = 0.01      # embedding差のL2ノルム閾値
BATCH_SIZE = 5         # YOLO検出を5枚ずつ処理

# ========= キャッシュ =========
_cached_cards = []  # [{'box':(x,y,w,h), 'embedding': ndarray or None, 'result':(name, box) or None}]

# ========= パス設定 =========
def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    else:
        return Path(__file__).resolve().parent


BASE_DIR = get_base_dir()

YOLO_ONNX = BASE_DIR / "best.onnx"
DINO_ONNX = BASE_DIR / "dinov2_small.onnx"   # ← Base版
FAISS_IDX = BASE_DIR / "card_vectors.faiss"
META_JSON = BASE_DIR / "card_meta.json"

CONF_THRESH = 0.65


# ========= グローバルキャッシュ =========
_yolo_session = None
_dino_session = None
_faiss_index = None
_meta = None


# ========= ローダ =========
def get_yolo():
    global _yolo_session
    if _yolo_session is None:
        _yolo_session = ort.InferenceSession(
            str(YOLO_ONNX),
            providers=["CPUExecutionProvider"]
        )
    return _yolo_session


def get_dino():
    global _dino_session
    if _dino_session is None:
        _dino_session = ort.InferenceSession(
            str(DINO_ONNX),
            providers=["CPUExecutionProvider"]
        )
    return _dino_session


def get_faiss():
    global _faiss_index
    if _faiss_index is None:
        _faiss_index = faiss.read_index(str(FAISS_IDX))
    return _faiss_index


def get_meta():
    global _meta
    if _meta is None:
        with open(META_JSON, "r", encoding="utf-8") as f:
            _meta = json.load(f)
    return _meta


# ========= 前処理 =========
def preprocess_yolo(img):
    img_lb, r, dw, dh = letterbox(img, (640, 640))
    img_lb = img_lb.astype(np.float32) / 255.0
    img_lb = np.transpose(img_lb, (2, 0, 1))
    img_lb = np.expand_dims(img_lb, 0)
    return img_lb, r, dw, dh


def preprocess_dino(pil_img):
    w, h = pil_img.size

    x1 = int(w * 0.080)
    y1 = int(h * 0.112)
    x2 = int(w * 0.920)
    y2 = int(h * 0.553)

    region = pil_img.crop((x1, y1, x2, y2))

    img = np.array(region)
    img = cv2.resize(img, (224, 224))

    img = img.astype(np.float32) / 255.0

    # 🔥 float32でmean/stdを作る
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)

    img = (img - mean) / std

    img = np.transpose(img, (2, 0, 1))
    img = np.expand_dims(img, 0)

    return img.astype(np.float32) 



def ensure_upright(bgr_crop):
    h, w = bgr_crop.shape[:2]
    if w > h:
        return cv2.rotate(bgr_crop, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return bgr_crop


# ========= YOLO NMS =========
def run_yolo(img_bgr, conf_thresh):
    session = get_yolo()

    orig_h, orig_w = img_bgr.shape[:2]

    input_tensor, r, dw, dh = preprocess_yolo(img_bgr)

    outputs = session.run(
        None,
        {session.get_inputs()[0].name: input_tensor}
    )

    output = outputs[0][0]  # (5, 8400)

    boxes = []
    scores = []

    for i in range(output.shape[1]):

        x = output[0, i]
        y = output[1, i]
        w = output[2, i]
        h = output[3, i]
        conf = output[4, i]

        if conf < conf_thresh:
            continue

        # ---- letterbox補正 ----
        x -= dw
        y -= dh

        x /= r
        y /= r
        w /= r
        h /= r

        x1 = int(x - w / 2)
        y1 = int(y - h / 2)

        boxes.append([x1, y1, int(w), int(h)])
        scores.append(float(conf))

    indices = cv2.dnn.NMSBoxes(boxes, scores, conf_thresh, 0.5)

    final_boxes = []
    if len(indices) > 0:
        for i in indices.flatten():
            final_boxes.append(boxes[i])

    return final_boxes

# ========= メイン検出関数 =========
def detect_cards(img_bgr, conf_thresh=CONF_THRESH, log_perf=False, batch_size=5):
    global _cached_cards
    t0 = time.time()
    faiss_index = get_faiss()
    meta = get_meta()
    dino_session = get_dino()

    boxes = run_yolo(img_bgr, conf_thresh)
    new_cache = []
    detections = []

    embed_time = 0.0
    search_time = 0.0
    batch_count = 0

    # --- キャッシュマップ作成 ---
    cache_map = _cached_cards.copy()

    for (x, y, w, h) in boxes:
        crop = img_bgr[y:y+h, x:x+w]
        if crop.size == 0:
            continue
        crop = ensure_upright(crop)
        pil_crop = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))

        feat = simple_feature(pil_crop)
        cached_card = None
        for c in cache_map:
            if is_same_card((x,y,w,h), feat, c):
                cached_card = c
                break

        do_dino = True
        if cached_card is not None and cached_card['embedding'] is not None:
            # 前回と同じ → DINOスキップ
            result = cached_card['result']
            embedding = cached_card['embedding']
            do_dino = False

        if do_dino:
            if batch_count < batch_size:
                te0 = time.time()
                dino_input = preprocess_dino(pil_crop)
                embedding = dino_session.run(
                    None, {dino_session.get_inputs()[0].name: dino_input}
                )[0]
                embedding = embedding.mean(axis=1)
                embedding /= np.linalg.norm(embedding, axis=1, keepdims=True)
                embedding = embedding.astype(np.float32)
                te1 = time.time()
                embed_time += te1 - te0

                # FAISS検索
                D, I = faiss_index.search(embedding, 1)
                te2 = time.time()
                search_time += te2 - te1

                sim = float(D[0,0])*100.0
                topid = int(I[0,0])
                name = meta[topid].get("card_name","Unknown")
                result = (f"{name} ({sim:.1f}%)", (x,y,w,h))
                batch_count += 1
            else:
                embedding = None
                result = None

        new_cache.append({
            'box': (x,y,w,h),
            'embedding': embedding,
            'simple_feat': feat,
            'result': result
        })

        if result is not None:
            detections.append(result)

    # --- 消えたカードはキャッシュから除外 ---
    _cached_cards = new_cache

    if log_perf:
        total_ms = (time.time()-t0)*1000
        print(f"[DETECT_PERF] total={total_ms:.1f}ms (embed={embed_time*1000:.1f}ms search={search_time*1000:.1f}ms)")

    return detections

# ========= キャッシュ差分判定用簡易特徴 =========
def simple_feature(pil_crop, size=(32,32)):
    """差分判定用に縮小画像を flatten して float32 に"""
    img = pil_crop.resize(size).convert("L")  # グレースケール
    arr = np.array(img, dtype=np.float32).flatten()
    arr /= 255.0
    return arr

def is_same_card(box, feat, cached_card, pos_thresh=POSITION_THRESH, feat_thresh=EMB_THRESH):
    """位置と簡易特徴で前回と同じか判定"""
    x, y, w, h = box
    cx, cy, cw, ch = cached_card['box']
    if abs(x-cx) > pos_thresh or abs(y-cy) > pos_thresh \
       or abs(w-cw) > pos_thresh or abs(h-ch) > pos_thresh:
        return False
    # 簡易特徴差分
    diff = np.linalg.norm(feat - cached_card['simple_feat'])
    return diff <= feat_thresh

# ========= 補助関数 =========
def preprocess_embedding(pil_crop):
    """キャッシュ用にembeddingのみ取得（簡易）"""
    dino_input = preprocess_dino(pil_crop)
    embedding = get_dino().run(None, {get_dino().get_inputs()[0].name: dino_input})[0]
    embedding = embedding.mean(axis=1)
    embedding /= np.linalg.norm(embedding, axis=1, keepdims=True)
    return embedding.astype(np.float32)

def letterbox(img, new_shape=(640, 640), color=(114, 114, 114)):
    shape = img.shape[:2]  # h, w

    r = min(new_shape[0] / shape[0], new_shape[1] / shape[1])
    new_unpad = (int(round(shape[1] * r)), int(round(shape[0] * r)))

    dw = new_shape[1] - new_unpad[0]
    dh = new_shape[0] - new_unpad[1]

    dw /= 2
    dh /= 2

    img = cv2.resize(img, new_unpad, interpolation=cv2.INTER_LINEAR)

    top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
    left, right = int(round(dw - 0.1)), int(round(dw + 0.1))

    img = cv2.copyMakeBorder(
        img, top, bottom, left, right,
        cv2.BORDER_CONSTANT, value=color
    )

    return img, r, dw, dh