# check_implementation.py
import sys

with open('client_main.py', 'r', encoding='utf-8') as f:
    content = f.read()

print("="*60)
print("実装チェック結果")
print("="*60)

# 問題のあるパターン
bad_patterns = [
    ('cap.read()', '直接 cap.read() を使用'),
    ('_Camera__camera', 'プライベートメンバへ直接アクセス'),
]

# 正しいパターン
good_patterns = [
    ('get_latest_frame()', 'フレームキャッシュを使用'),
    ('client_camera.cameras', 'CameraClient を介してアクセス'),
]

print("\n[問題のあるパターン]")
for pattern, desc in bad_patterns:
    if pattern in content:
        print(f"  ✗ {desc}: {pattern}")
    else:
        print(f"  ✓ {desc}: 使用されていません")

print("\n[正しいパターン]")
for pattern, desc in good_patterns:
    if pattern in content:
        print(f"  ✓ {desc}: 使用されています")
    else:
        print(f"  ✗ {desc}: 使用されていません")

print("\n" + "="*60)