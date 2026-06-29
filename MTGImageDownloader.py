import json
import os
import requests
import time
import re
import unicodedata

# ===== 設定 =====
BULK_JSON_PATH = r"D:\MTG\unique-artwork.json"
OUTPUT_DIR = r"D:\MTG\allimages"
SLEEP_TIME = 0.3

# -------------------------------------
# ASCII変換 + ファイル名安全化
# -------------------------------------
def sanitize(s: str) -> str:
    if not s:
        return "unknown"

    # アクセント除去（ó → o など）
    s = unicodedata.normalize('NFKD', s)
    s = s.encode('ascii', 'ignore').decode('ascii')

    # 許可文字以外を削除
    s = re.sub(r'[^a-zA-Z0-9_\- ]+', '', s)

    # スペースを _
    s = s.replace(' ', '_')

    # 連続 _ を1つに
    s = re.sub(r'_+', '_', s)

    return s.lower().strip("_")

# -------------------------------------
# frame_effects / promo_types を結合
# -------------------------------------
def build_suffix(card: dict) -> str:
    parts = []
    fe = card.get("frame_effects")
    if fe:
        parts.append("-".join(fe))
    pt = card.get("promo_types")
    if pt:
        parts.append("-".join(pt))
    return "-".join(parts) if parts else ""

# -------------------------------------
# 画像を保存
# -------------------------------------
def save_image(url: str, filepath: str):
    try:
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            with open(filepath, "wb") as out:
                out.write(resp.content)
            print(f"✅ Saved: {filepath}")
            return True
        else:
            print(f"⚠ Failed ({resp.status_code}): {url}")
    except Exception as e:
        print(f"⚠ Error downloading {url}: {e}")
    return False

# -------------------------------------
# メイン処理
# -------------------------------------
def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    print("📂 Bulk JSON読み込み:", BULK_JSON_PATH)
    with open(BULK_JSON_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    print(f"✅ JSON内カード総数: {len(data)}\n")

    count_saved = 0
    count_skipped = 0

    try:
        for card in data:
            set_code = sanitize(card.get("set", "UNK").upper())
            cnum = sanitize(card.get("collector_number", "X"))
            suffix = sanitize(build_suffix(card))

            # ---------- 片面カード ----------
            if "image_uris" in card:
                name = sanitize(card.get("name", "unknown"))
                url = card["image_uris"].get("normal")

                if url:
                    filename = f"{name}__{set_code}__{cnum}"
                    if suffix:
                        filename += f"__{suffix}"
                    filename += ".jpg"

                    filepath = os.path.join(OUTPUT_DIR, filename)

                    if os.path.exists(filepath):
                        count_skipped += 1
                    else:
                        if save_image(url, filepath):
                            count_saved += 1
                        time.sleep(SLEEP_TIME)

            # ---------- 両面カード ----------
            elif "card_faces" in card:
                face_names = [
                    sanitize(face.get("name", f"face{i+1}"))
                    for i, face in enumerate(card["card_faces"])
                ]
                joined_name = "__".join(face_names)

                for i, face in enumerate(card["card_faces"]):
                    if "image_uris" not in face:
                        continue

                    url = face["image_uris"].get("normal")
                    if not url:
                        continue

                    side = "front" if i == 0 else "back"

                    fname = f"{joined_name}__{set_code}__{cnum}__{side}"
                    if suffix:
                        fname += f"__{suffix}"
                    fname += ".jpg"

                    filepath = os.path.join(OUTPUT_DIR, fname)

                    if os.path.exists(filepath):
                        count_skipped += 1
                        continue

                    if save_image(url, filepath):
                        count_saved += 1

                    time.sleep(SLEEP_TIME)

    except KeyboardInterrupt:
        print("\n🛑 中断されました（Ctrl+C）")

    print("\n===== ダウンロード完了 / 中断 =====")
    print(f"保存済み: {count_saved}, スキップ: {count_skipped}")

if __name__ == "__main__":
    main()
