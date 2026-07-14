# # find_bad_code.py
# import re

# print("="*60)
# print("問題コードの行番号特定")
# print("="*60)

# with open('client_main.py', 'r', encoding='utf-8') as f:
#     lines = f.readlines()

# bad_patterns = [
#     (r'\.read\(\)', 'cap.read() または類似'),
#     (r'_Camera__camera', 'プライベートメンバ直接アクセス'),
# ]

# print("\n[問題のある行]")
# for i, line in enumerate(lines, 1):
#     for pattern, desc in bad_patterns:
#         if re.search(pattern, line):
#             # コメント行は除外
#             stripped = line.strip()
#             if not stripped.startswith('#'):
#                 print(f"  行 {i}: {desc}")
#                 print(f"    → {line.strip()}")

# print("\n" + "="*60)
# find_bad_code_v2.py
print("="*60)
print("問題コードの行番号特定（簡易検索版）")
print("="*60)

with open('client_main.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

print("\n[.read() が含まれる行]")
for i, line in enumerate(lines, 1):
    if '.read()' in line and not line.strip().startswith('#'):
        print(f"  行 {i}: {line.strip()}")

print("\n[_Camera__camera が含まれる行]")
for i, line in enumerate(lines, 1):
    if '_Camera__camera' in line and not line.strip().startswith('#'):
        print(f"  行 {i}: {line.strip()}")

print("\n[cap 変数の定義がある行]")
for i, line in enumerate(lines, 1):
    if 'cap =' in line and not line.strip().startswith('#'):
        print(f"  行 {i}: {line.strip()}")

print("\n" + "="*60)