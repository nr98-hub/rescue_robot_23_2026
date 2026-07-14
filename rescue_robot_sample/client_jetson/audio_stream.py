import socket
import threading
import sounddevice as sd
import numpy as np
import time
from scipy.signal import butter, lfilter

# 音声設定
RATE = 44100
CHANNELS = 1
CHUNK = 1024

NOISE_GATE_THRESHOLD = 0.05  # 音量閾値（0.0〜1.0）。環境に合わせて調整（0.01〜0.05）
HIGH_PASS_FREQ = 100         # ハイパスフィルタのカットオフ周波数（Hz）

# フィルタ係数を事前計算
b_hp, a_hp = butter(4, HIGH_PASS_FREQ / (0.5 * RATE), btype='high')

class AudioStreamer:
    def __init__(self, server_address, server_port):
        self.server_address = server_address
        self.server_port = server_port
        self.client_socket = None
        self.is_streaming = False
        self.stop_event = threading.Event()
        self.control_thread = None
        self.stream = None
        
        # 送信バッファ
        self.send_buffer = bytearray()
        self.buffer_lock = threading.Lock()
        self.BUFFER_THRESHOLD = CHUNK * 2

        # ★デバイス指定（arecord で確認したカード 2 = デバイス番号 3 前後を想定）
        # 必ず sd.query_devices() で実際の番号を確認してください
        self.device_id = None  

    def connect(self):
        self.client_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.client_socket.settimeout(5)
        try:
            self.client_socket.connect((self.server_address, self.server_port))
            self.client_socket.settimeout(None)
            self.client_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            print(f"サーバー {self.server_address}:{self.server_port} に接続しました")
            return True
        except Exception as e:
            print(f"接続エラー：{e}")
            return False

    def control_listener(self):
        try:
            while not self.stop_event.is_set():
                try:
                    control = self.client_socket.recv(1)
                    if not control:
                        print("サーバーから切断されました")
                        self.stop_event.set()
                        break

                    if control == b'0':
                        print("マイク OFF 指示を受信")
                        self.is_streaming = False
                    elif control == b'1':
                        print("マイク ON 指示を受信")
                        self.is_streaming = True
                except socket.timeout:
                    continue
                except Exception as e:
                    print(f"制御受信エラー：{e}")
                    break
        finally:
            self.stop_event.set()

    def audio_callback(self, indata, frames, time, status):
        if status:
            print(f"Audio Status: {status}")
        
        if not self.is_streaming:
            return

        try:
            # ★1. ハイパスフィルタ適用（低音ノイズ除去）
            filtered = lfilter(b_hp, a_hp, indata[:, 0])
            
            # ★2. 音量チェック（ノイズゲート）
            # 音量が閾値以下の場合は、無音として扱う（ノイズを送らない）
            rms = np.sqrt(np.mean(filtered ** 2))
            if rms < NOISE_GATE_THRESHOLD:
                # 閾値未満の場合はゼロ埋めデータを送信（ノイズ抑制）
                audio_int16 = np.zeros_like(filtered, dtype=np.int16)
            else:
                # 閾値以上の場合は通常通り変換
                audio_int16 = np.clip(filtered * 32767, -32768, 32767).astype(np.int16)
            
            # バッファに追加
            with self.buffer_lock:
                self.send_buffer.extend(audio_int16.tobytes())
                
                if len(self.send_buffer) >= self.BUFFER_THRESHOLD:
                    try:
                        self.client_socket.sendall(bytes(self.send_buffer))
                        self.send_buffer.clear()
                    except Exception as e:
                        print(f"送信エラー：{e}")
                        self.stop_event.set()
                        
        except Exception as e:
            print(f"音声変換エラー：{e}")

    def buffer_flusher(self):
        while not self.stop_event.is_set():
            time.sleep(0.1)
            
            if self.is_streaming:
                with self.buffer_lock:
                    if len(self.send_buffer) > 0:
                        try:
                            self.client_socket.sendall(bytes(self.send_buffer))
                            self.send_buffer.clear()
                        except Exception as e:
                            print(f"フラッシュエラー：{e}")

    def start(self):
        # ★利用可能なデバイスを表示
        print("\n--- 利用可能なオーディオデバイス ---")
        devices = sd.query_devices()
        for i, dev in enumerate(devices):
            if dev['max_input_channels'] > 0:
                print(f"ID {i}: {dev['name']} (入力チャンネル：{dev['max_input_channels']})")
        print("-----------------------------------\n")

        if not self.connect():
            return

        self.control_thread = threading.Thread(target=self.control_listener, daemon=True)
        self.control_thread.start()

        self.flusher_thread = threading.Thread(target=self.buffer_flusher, daemon=True)
        self.flusher_thread.start()

        # ★デバイス指定（USB マイクを探す）
        # 自動的に USB マイクを探すロジック
        if self.device_id is None:
            for i, dev in enumerate(devices):
                if 'USB' in dev['name'] and dev['max_input_channels'] > 0:
                    self.device_id = i
                    print(f"USB マイクを自動検出：ID {i} ({dev['name']})")
                    break
        
        # 音声ストリーム開始
        self.stream = sd.InputStream(
            samplerate=RATE,
            channels=CHANNELS,
            blocksize=CHUNK,
            dtype='float32',
            callback=self.audio_callback,
            device=self.device_id  # ★指定されたデバイスを使用
        )
        self.stream.start()
        print("音声ストリーム開始。サーバーからの指示を待っています...")
        print(f"ノイズゲート閾値：{NOISE_GATE_THRESHOLD} (大きすぎると声が拾えません)")

        try:
            while not self.stop_event.is_set():
                time.sleep(0.5)
        except KeyboardInterrupt:
            print("キーボード中断を検出")
        finally:
            self.stop()

    def stop(self):
        print("シャットダウン処理中...")
        self.stop_event.set()
        
        if self.is_streaming and len(self.send_buffer) > 0:
            try:
                self.client_socket.sendall(bytes(self.send_buffer))
            except:
                pass
        
        if self.stream:
            self.stream.stop()
            self.stream.close()
        
        if self.client_socket:
            self.client_socket.close()
            
        print("終了しました")

if __name__ == "__main__":
    server_address = "192.168.6.100"
    server_port = 12345

    streamer = AudioStreamer(server_address, server_port)
    streamer.start()