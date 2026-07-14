#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
カメラストリーミング デバッグツール
問題の切り分けを行います。
"""

import cv2
import socket
import struct
import time
import threading
import sys

class CameraDebugger:
    def __init__(self, camera_index=0):
        self.camera_index = camera_index
        self.cap = None
        self.test_results = {}
        
    def step1_check_camera_init(self):
        """ステップ 1: カメラの初期化テスト"""
        print("\n" + "="*60)
        print("[STEP 1] カメラ初期化テスト")
        print("="*60)
        
        # 複数のバックエンドを試す
        backends = [
            (cv2.CAP_V4L2, "V4L2"),
            (cv2.CAP_ANY, "ANY"),
        ]
        
        for backend, name in backends:
            print(f"\n--- バックエンド：{name} ---")
            cap = cv2.VideoCapture(self.camera_index, backend)
            
            if cap.isOpened():
                print(f"[OK] {name} でカメラを開けました")
                
                # プロパティ確認
                width = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
                height = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
                fps = cap.get(cv2.CAP_PROP_FPS)
                print(f"    解像度：{width}x{height}")
                print(f"    FPS: {fps}")
                
                # プロパティ設定テスト
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                cap.set(cv2.CAP_PROP_FPS, 30)
                
                time.sleep(0.5)  # 設定反映待ち
                
                new_width = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
                new_height = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
                print(f"    設定後：{new_width}x{new_height}")
                
                self.cap = cap
                self.test_results['init'] = True
                return True
            else:
                print(f"[NG] {name} でカメラを開けませんでした")
                cap.release()
        
        self.test_results['init'] = False
        return False
    
    def step2_check_frame_capture(self, num_frames=30):
        """ステップ 2: フレーム取得テスト"""
        print("\n" + "="*60)
        print(f"[STEP 2] フレーム取得テスト ({num_frames}フレーム)")
        print("="*60)
        
        if not self.test_results.get('init', False):
            print("[SKIP] 初期化に失敗しているためスキップします")
            return False
        
        success_count = 0
        fail_count = 0
        
        # ウェイトアップ（10 フレーム読み捨て）
        print("ウェイトアップ中...")
        for _ in range(10):
            self.cap.read()
        time.sleep(0.5)
        
        # 本テスト
        start_time = time.time()
        for i in range(num_frames):
            ret, frame = self.cap.read()
            if ret and frame is not None:
                success_count += 1
                if i % 10 == 0:
                    print(f"  フレーム {i}: OK (形状：{frame.shape})")
            else:
                fail_count += 1
                print(f"  フレーム {i}: NG (ret={ret}, frame={frame})")
        
        elapsed = time.time() - start_time
        fps = num_frames / elapsed if elapsed > 0 else 0
        
        print(f"\n結果：成功 {success_count}/{num_frames}, 失敗 {fail_count}")
        print(f"実効 FPS: {fps:.2f}")
        
        self.test_results['capture'] = (fail_count == 0)
        return fail_count == 0
    
    def step3_check_encoding(self):
        """ステップ 3: JPEG エンコードテスト"""
        print("\n" + "="*60)
        print("[STEP 3] JPEG エンコードテスト")
        print("="*60)
        
        if not self.test_results.get('capture', False):
            print("[SKIP] フレーム取得に失敗しているためスキップします")
            return False
        
        ret, frame = self.cap.read()
        if not ret or frame is None:
            print("[NG] テスト用フレームの取得に失敗")
            return False
        
        # エンコードテスト
        encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), 40]
        result, encimg = cv2.imencode('.jpg', frame, encode_param)
        
        if result and encimg is not None:
            data = encimg.tobytes()
            print(f"[OK] エンコード成功")
            print(f"    元サイズ：{frame.nbytes} bytes")
            print(f"    圧縮後：{len(data)} bytes")
            print(f"    圧縮率：{len(data)/frame.nbytes*100:.1f}%")
            self.test_results['encoding'] = True
            return True
        else:
            print("[NG] エンコードに失敗")
            self.test_results['encoding'] = False
            return False
    
    def step4_check_thread_safety(self, duration=3.0):
        """ステップ 4: スレッド競合テスト"""
        print("\n" + "="*60)
        print(f"[STEP 4] スレッド競合テスト ({duration}秒)")
        print("="*60)
        
        if not self.test_results.get('capture', False):
            print("[SKIP] フレーム取得に失敗しているためスキップします")
            return False
        
        self.thread_read_success = 0
        self.thread_read_fail = 0
        self.thread_main_success = 0
        self.thread_main_fail = 0
        self.test_running = True
        
        def reader_thread():
            while self.test_running:
                ret, _ = self.cap.read()
                if ret:
                    self.thread_read_success += 1
                else:
                    self.thread_read_fail += 1
                time.sleep(0.01)  # 送信ループ想定
        
        # スレッド起動
        t = threading.Thread(target=reader_thread, daemon=True)
        t.start()
        
        # メインスレッドでも読み込み
        start_time = time.time()
        while time.time() - start_time < duration:
            ret, _ = self.cap.read()
            if ret:
                self.thread_main_success += 1
            else:
                self.thread_main_fail += 1
            time.sleep(0.03)  # 推論ループ想定
        
        self.test_running = False
        t.join(timeout=1)
        
        print(f"\nスレッド側：成功 {self.thread_read_success}, 失敗 {self.thread_read_fail}")
        print(f"メイン側：成功 {self.thread_main_success}, 失敗 {self.thread_main_fail}")
        
        total_fail = self.thread_read_fail + self.thread_main_fail
        if total_fail > 0:
            print(f"[NG] 競合により {total_fail} 回の読み込み失敗が発生")
            print("    → 1 つのスレッドでのみ cap.read() を実行する必要があります")
            self.test_results['thread_safety'] = False
        else:
            print("[OK] 競合は検出されませんでした")
            self.test_results['thread_safety'] = True
        
        return total_fail == 0
    
    def step5_check_server_communication(self, server_ip='192.168.6.100', server_port=5000):
        """ステップ 5: サーバー通信テスト（簡易版）"""
        print("\n" + "="*60)
        print(f"[STEP 5] サーバー通信テスト ({server_ip}:{server_port})")
        print("="*60)
        
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5.0)
            sock.connect((server_ip, server_port))
            print(f"[OK] サーバーに接続できました")
            
            # 1 秒間受信テスト
            print("カメラ要求の受信を待機中...")
            start_time = time.time()
            received_count = 0
            
            while time.time() - start_time < 3.0:
                try:
                    data = sock.recv(1)
                    if data:
                        cam_id = struct.unpack('>B', data)[0]
                        print(f"  受信：カメラ ID {cam_id}")
                        received_count += 1
                except socket.timeout:
                    break
            
            if received_count > 0:
                print(f"[OK] {received_count}回の要求を受信")
                self.test_results['server_comm'] = True
            else:
                print("[WARN] 要求を受信しませんでした（サーバー側の送信を確認）")
                self.test_results['server_comm'] = 'no_request'
            
            sock.close()
            return True
            
        except Exception as e:
            print(f"[NG] サーバー接続失敗：{e}")
            self.test_results['server_comm'] = False
            return False
    
    def run_all_tests(self, server_ip='192.168.6.100'):
        """全テストを実行"""
        print("\n" + "#"*60)
        print("# カメラストリーミング デバッグツール")
        print("#"*60)
        
        self.step1_check_camera_init()
        self.step2_check_frame_capture()
        self.step3_check_encoding()
        self.step4_check_thread_safety()
        self.step5_check_server_communication(server_ip)
        
        # 結果サマリー
        print("\n" + "="*60)
        print("[結果サマリー]")
        print("="*60)
        for key, value in self.test_results.items():
            status = "✓" if value is True else ("⚠" if value == 'no_request' else "✗")
            print(f"  {status} {key}: {value}")
        
        # 推奨アクション
        print("\n[推奨アクション]")
        if not self.test_results.get('init', False):
            print("  1. カメラの接続を確認してください")
            print("  2. ls -l /dev/video* でデバイスを確認")
            print("  3. sudo chmod 666 /dev/video0 で権限付与")
        elif not self.test_results.get('capture', False):
            print("  1. 解像度/FPS を下げて試してください")
            print("  2. USB 帯域幅不足の可能性があります")
            print("  3. 別の USB ポートを試してください")
        elif not self.test_results.get('thread_safety', False):
            print("  1. cap.read() を 1 つのスレッドでのみ実行")
            print("  2. フレームを共有変数に保存して他スレッドから参照")
        elif not self.test_results.get('server_comm', False):
            print("  1. サーバーが起動しているか確認")
            print("  2. ファイアウォール設定を確認")
        else:
            print("  全てのテストに合格しました。")
            print("  元のプログラムで問題が解決するか確認してください。")
        
        # クリーンアップ
        if self.cap:
            self.cap.release()
        cv2.destroyAllWindows()
        
        return all(v is True or v == 'no_request' for v in self.test_results.values())


if __name__ == '__main__':
    # 引数からカメラインデックスとサーバー IP を取得
    cam_idx = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    server_ip = sys.argv[2] if len(sys.argv) > 2 else '192.168.6.100'
    
    debugger = CameraDebugger(camera_index=cam_idx)
    success = debugger.run_all_tests(server_ip=server_ip)
    
    sys.exit(0 if success else 1)