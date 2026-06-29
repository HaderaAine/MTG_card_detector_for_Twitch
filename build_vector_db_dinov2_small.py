import os
import sys
import json
import glob
import argparse
import numpy as np
from PIL import Image
import torch
from transformers import AutoImageProcessor, AutoModel

# --- パス設定 ---
IMAGES_DIR = r"D:\MTG\allimages"
OUT_DIR    = r"D:\MTG"

META_JSON  = os.path.join(OUT_DIR, "card_meta.json")
VEC_NPY    = os.path.join(OUT_DIR, "card_full_vectors.npy")
FAISS_IDX  = os.path.join(OUT_DIR, "card_vectors.faiss")

MODEL_NAME = "facebook/dinov2-small"


# --- DINOv2 ロード ---
def load_dino():
    print("🧠 Loading DINOv2 model:", MODEL_NAME)
    processor = AutoImageProcessor.from_pretrained(MODEL_NAME)
    model = AutoModel.from_pretrained(MODEL_NAME)
    model.eval()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    print(f"✅ Model loaded on device: {device}")
    return model, processor, device


def embed_image(path, model, processor, device):
    """
    カード画像を読み込み → 指定矩形 (0.080,0.112)～(0.920,0.553) を切り取り → 特徴量ベクトル化
    """
    img = Image.open(path).convert("RGB")
    w, h = img.size
    x1 = int(w * 0.080)
    y1 = int(h * 0.112)
    x2 = int(w * 0.920)
    y2 = int(h * 0.553)

    region = img.crop((x1, y1, x2, y2))

    inputs = processor(images=region, return_tensors="pt").to(device)
    with torch.no_grad():
        feats = model(**inputs).last_hidden_state.mean(dim=1)
        feats = feats / feats.norm(dim=-1, keepdim=True)
    return feats.squeeze(0).cpu().numpy().astype("float32")


def parse_meta_from_filename(filename: str):
    base = os.path.basename(filename)
    stem, _ = os.path.splitext(base)
    parts = stem.split("__")
    card_name = parts[0] if len(parts) > 0 else "Unknown"
    set_code  = parts[1] if len(parts) > 1 else "UNK"
    collector = parts[2] if len(parts) > 2 else "X"
    suffix    = parts[3] if len(parts) > 3 else ""
    return card_name, set_code, collector, suffix


# --- 既存 DB ロード ---
def load_existing_db():
    """
    既存のメタ・ベクトル・Faiss をロード（存在しなければ (None, None, None) を返す）
    """
    if not (os.path.exists(META_JSON) and os.path.exists(VEC_NPY) and os.path.exists(FAISS_IDX)):
        return None, None, None

    print("📂 Loading existing DB...")
    with open(META_JSON, "r", encoding="utf-8") as f:
        meta = json.load(f)

    vectors = np.load(VEC_NPY)

    import faiss
    index = faiss.read_index(FAISS_IDX)

    print(f"  - meta entries : {len(meta)}")
    print(f"  - vectors shape: {vectors.shape}")
    return meta, vectors, index


# --- 新規ファイル検出 ---
def detect_new_files(img_files, existing_meta):
    """
    既存メタにないファイルのみ返す
    """
    if existing_meta is None:
        # 既存DBがない場合は全件が新規
        return img_files

    existing_files = {m["filename"] for m in existing_meta}
    new_files = [f for f in img_files if os.path.basename(f) not in existing_files]
    return new_files


# --- Faiss Index 作成 ---
def build_index_flatip(vectors: np.ndarray):
    import faiss
    d = vectors.shape[1]
    print(f"🛠 Faiss(IndexFlatIP) 構築中… ベクトル数={len(vectors)}, 次元={d}")
    index = faiss.IndexFlatIP(d)
    index.add(vectors)
    return index


# --- 完全新規作成（全再構築） ---
def rebuild_db(img_files, model, processor, device):
    print("🚧 Rebuild mode: 全画像を埋め込み直します")

    vectors = []
    meta = []

    for i, path in enumerate(img_files):
        vec = embed_image(path, model, processor, device)
        vectors.append(vec)

        name, set_code, cnum, suffix = parse_meta_from_filename(path)
        meta.append({
            "id": i,
            "filename": os.path.basename(path),
            "card_name": name,
            "set": set_code,
            "collector_number": cnum,
            "suffix": suffix
        })

        if (i + 1) % 50 == 0 or (i + 1) == len(img_files):
            print(f"  ... embedded {i+1}/{len(img_files)}")

    vectors = np.vstack(vectors).astype("float32")
    np.save(VEC_NPY, vectors)
    with open(META_JSON, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print(f"✅ ベクトル保存: {vectors.shape} → {VEC_NPY}")
    print(f"✅ メタ保存   : {len(meta)}件 → {META_JSON}")

    index = build_index_flatip(vectors)
    import faiss
    faiss.write_index(index, FAISS_IDX)
    print(f"✅ Faiss(IndexFlatIP) 再構築完了 → {FAISS_IDX}")


# --- 既存 DB への追記 ---
def append_new_entries(new_vecs, new_meta, old_vecs, old_meta, index):
    """
    既存 DB に追記して保存
    new_vecs: shape (N_new, d)
    new_meta: list of dict
    old_vecs: shape (N_old, d)
    old_meta: list of dict
    index   : faiss.IndexFlatIP (既に old_vecs が add 済み)
    """
    import faiss

    # ベクトル結合
    all_vectors = np.vstack([old_vecs, new_vecs]).astype("float32")
    np.save(VEC_NPY, all_vectors)

    # メタ結合
    updated_meta = old_meta + new_meta
    with open(META_JSON, "w", encoding="utf-8") as f:
        json.dump(updated_meta, f, ensure_ascii=False, indent=2)

    # Faiss に新規ベクトルを追加
    index.add(new_vecs.astype("float32"))
    faiss.write_index(index, FAISS_IDX)

    print(f"✅ 追記後ベクトル shape: {all_vectors.shape} → {VEC_NPY}")
    print(f"✅ 追記後メタ件数      : {len(updated_meta)}件 → {META_JSON}")
    print(f"✅ Faiss(IndexFlatIP) を追記保存 → {FAISS_IDX}")

    return updated_meta, all_vectors


# --- 差分追加モード ---
def append_mode(img_files, model, processor, device):
    old_meta, old_vectors, old_index = load_existing_db()

    # 既存 DB がない場合は全件新規作成
    if old_meta is None:
        print("⚠ 既存DBがないため、append ではなく全件新規作成します。")
        rebuild_db(img_files, model, processor, device)
        return

    target_files = detect_new_files(img_files, old_meta)

    if not target_files:
        print("✨ 新しい画像はありません。処理をスキップします。")
        return

    print(f"🔍 append mode: 新規画像 {len(target_files)} 件を処理します。")

    new_vectors = []
    new_meta = []
    start_id = len(old_meta)

    for i, path in enumerate(target_files):
        vec = embed_image(path, model, processor, device)
        new_vectors.append(vec)

        name, set_code, cnum, suffix = parse_meta_from_filename(path)
        new_meta.append({
            "id": start_id + i,  # 既存メタ件数からの連番
            "filename": os.path.basename(path),
            "card_name": name,
            "set": set_code,
            "collector_number": cnum,
            "suffix": suffix
        })

        if (i + 1) % 50 == 0 or (i + 1) == len(target_files):
            print(f"  ... embedded {i+1}/{len(target_files)}")

    new_vectors = np.vstack(new_vectors).astype("float32")

    append_new_entries(
        new_vecs=new_vectors,
        new_meta=new_meta,
        old_vecs=old_vectors,
        old_meta=old_meta,
        index=old_index
    )


def main():
    parser = argparse.ArgumentParser(
        description="DINOv2 で MTG カード埋め込み DB 構築 (crop 0.080–0.920, 0.112–0.553)"
    )
    parser.add_argument(
        "--mode",
        choices=["rebuild", "append"],
        default="append",
        help="rebuild: 全件再構築 / append: 新規画像のみ追加"
    )
    args = parser.parse_args()

    # 画像リスト
    img_files = sorted(
        glob.glob(os.path.join(IMAGES_DIR, "*.jpg")) +
        glob.glob(os.path.join(IMAGES_DIR, "*.png"))
    )
    if not img_files:
        print("❌ 画像が見つかりません:", IMAGES_DIR)
        sys.exit(1)

    print(f"📷 対象画像枚数: {len(img_files)}")
    print(f"🔧 mode = {args.mode}")

    model, processor, device = load_dino()

    if args.mode == "rebuild":
        rebuild_db(img_files, model, processor, device)
    elif args.mode == "append":
        append_mode(img_files, model, processor, device)
    else:
        print("❌ 不明な mode です:", args.mode)
        sys.exit(1)


if __name__ == "__main__":
    main()