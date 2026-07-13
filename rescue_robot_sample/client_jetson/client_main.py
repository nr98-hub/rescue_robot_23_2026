from .client_comm import ClientComm, take_controller
from .motor_control import (
    pwm_setup, DCMotor, ServoMotor, OmniControl, StepperMotor
)
from .camera_stream import CameraClient
from .yolo_inference_onnx import YOLOInferenceONNX
import time
import threading

# ==========================================
# YOLO推論・送信専用スレッド関数（モデルは引数で受け取る）
# ==========================================
def yolo_tracking_loop(stop_event, camera_client, shared_data, comm, model, conf_threshold=0.3):
    """
    常時YOLO推論を行い、バウンディングボックス情報をPCへ送信する
    ※モデルのロードは外で完了している前提
    """
    print("[YOLO Thread] Model already loaded. Starting tracking loop.")
    
    while not stop_event.is_set():
        frame = shared_data.get('frame')
        if frame is None:
            time.sleep(0.01)
            continue
        
        try:
            results = model.run_inference(frame)
            boxes = []
            for r in results:
                if r['conf'] > conf_threshold:
                    boxes.append({
                        'x1': int(r['x1']), 'y1': int(r['y1']),
                        'x2': int(r['x2']), 'y2': int(r['y2']),
                        'conf': float(r['conf'])
                    })
            comm.send_message({"boxes": boxes})
        except Exception as e:
            print(f"[YOLO Thread] Inference error: {e}")
            
        time.sleep(0.05) 

# ==========================================
# I2Cリトライ用ラッパー（Remote I/O error 対策）
# ==========================================
def safe_i2c_call(func, *args, max_retries=3, **kwargs):
    for i in range(max_retries):
        try:
            return func(*args, **kwargs)
        except OSError as e:
            if e.errno == 121 and i < max_retries - 1:
                print(f"[I2C Retry] Remote I/O error (Attempt {i+1}/{max_retries})")
                time.sleep(0.05) # I2Cバスが回復するのを待つ
            else:
                raise

def run():
    # ========================
    # 1. 初期設定・ピン割り当て
    # ========================
    auto_stop_event = threading.Event()
    shared_data = {'frame': None}

    max_pwm = 4095
    arm_servo_angles = [300, 300, 300]
    rescue_servo_angles = [100, 398]
    drop_servo_angle = 300
    camera_servo_angle = 300

    host = '192.168.7.2'
    port = 5000
    comm = ClientComm(host, port)

    camera_client = None
    try:
        camera_client = CameraClient(server_ip='192.168.7.2') 
        camera_client.connect()
    except Exception as e:
        print(f"[WARN] カメラクライアントの接続に失敗しました: {e}")

    # ==========================================
    # 【重要】YOLOモデルの事前ロード（スレッド外で実行）
    # ==========================================
    print("[INIT] Pre-loading YOLO model to avoid CPU spike during I2C init...")
    yolo_model = YOLOInferenceONNX(model_path='best_6.onnx')
    print("[INIT] YOLO model loaded successfully.")

    # --- ハードウェア初期化 ---
    print("[INIT] Initializing PCA9685 and motors...")
    pwm = pwm_setup()
    
    # 1. 足回り
    omni_pins = {
        'fl': {'pca': 0, 'gpio': 11}, 'fr': {'pca': 1, 'gpio': 13},
        'rl': {'pca': 2, 'gpio': 15}, 'rr': {'pca': 3, 'gpio': 19}
    }
    omni_drive = OmniControl(pwm, omni_pins, wheel_type='4wheel')

    # 2. アーム
    arm_motors = DCMotor(pwm)
    arm_dc_pins = [
        {'pca': 14, 'gpio': 31}, {'pca': 15, 'gpio': 33}, {'pca': 16, 'gpio': 35}
    ]
    for pin in arm_dc_pins:
        # リトライ処理でラップ
        safe_i2c_call(arm_motors.pca_setup, pin['pca'])
        arm_motors.gpio_setup(pin['gpio'])

    arm_servos = ServoMotor(pwm)
    for i, pin in enumerate([7, 8, 9]):
        safe_i2c_call(arm_servos.setup, pin, arm_servo_angles[i])

    # 3. 救助機構
    rescue_motor = DCMotor(pwm)
    for i in range(4, 7):
        safe_i2c_call(rescue_motor.pca_setup, i)
    for i in [21, 23, 29]:
        rescue_motor.gpio_setup(i)
    
    rescue_servos = ServoMotor(pwm)
    for i, pin in enumerate([10, 11]):
        safe_i2c_call(rescue_servos.setup, pin, rescue_servo_angles[i])

    drop_servo = ServoMotor(pwm)
    safe_i2c_call(drop_servo.setup, 12, drop_servo_angle)

    camera_servo = ServoMotor(pwm)
    safe_i2c_call(camera_servo.setup, 13, camera_servo_angle)
    
    print("[INIT] All hardware initialized.")

    # ==========================================
    # YOLO追跡スレッドの起動（初期化完了後に起動）
    # ==========================================
    yolo_thread = threading.Thread(
        target=yolo_tracking_loop,
        args=(auto_stop_event, camera_client, shared_data, comm, yolo_model),
        daemon=True
    )
    yolo_thread.start()

    try:
        listener_thread, stop_event, state, lock = comm.start_command_listener()

        while True:
            buttons, axes, hats = take_controller(state, lock=lock, debug=False)
            if camera_client:
                shared_data['frame'] = camera_client.get_frame()
            
            # 緊急停止
            if buttons[9] == 1:
                print("緊急停止！")
                auto_stop_event.set()
                omni_drive.stop()
                for pin in arm_dc_pins:
                    arm_motors.motor_control(pin['pca'], pin['gpio'], 0)
                rescue_motor.all_stop([21, 23, 29])
                time.sleep(0.5)
                continue

            # ========================
            # 2. 足回り制御 (常に手動)
            # ========================
            vx = -axes[1] if len(axes) > 1 else 0.0
            vy = axes[0] if len(axes) > 0 else 0.0
            vz = axes[2] if len(axes) > 2 else 0.0

            dead_zone = 0.15
            vx = vx if abs(vx) > dead_zone else 0.0
            vy = vy if abs(vy) > dead_zone else 0.0
            vz = vz if abs(vz) > dead_zone else 0.0

            if buttons[7] == 1:
                vx *= 0.3; vy *= 0.3; vz *= 0.3

            omni_drive.drive(vx, vy, vz)

            # ========================
            # 3. アーム制御 (DC 3 + サーボ 3)
            # ========================
            if buttons[0] == 1:
                arm_motors.motor_control(14, 31, max_pwm, forward=True)
            elif buttons[3] == 1:
                arm_motors.motor_control(14, 31, max_pwm, forward=False)
            else:
                arm_motors.motor_control(14, 31, 0)

            if buttons[7] == 1:
                if buttons[1] == 1:
                    arm_motors.motor_control(16, 35, max_pwm, forward=True)
                elif buttons[2] == 1:
                    arm_motors.motor_control(16, 35, max_pwm, forward=False)
                else:
                    arm_motors.motor_control(16, 35, 0)
                arm_motors.motor_control(15, 33, 0)
            else:
                if buttons[1] == 1:
                    arm_motors.motor_control(15, 33, max_pwm, forward=True)
                elif buttons[2] == 1:
                    arm_motors.motor_control(15, 33, max_pwm, forward=False)
                else:
                    arm_motors.motor_control(15, 33, 0)
                arm_motors.motor_control(16, 35, 0)

            if buttons[0] == 1 and buttons[7] == 1:
                arm_servo_angles[0] = arm_servos.servo_control(7, 500, 100, arm_servo_angles[0], 2, 1)
            elif buttons[3] == 1 and buttons[7] == 1:
                arm_servo_angles[0] = arm_servos.servo_control(7, 500, 100, arm_servo_angles[0], -2, 1)
            
            if buttons[1] == 1 and buttons[7] == 1:
                arm_servo_angles[1] = arm_servos.servo_control(8, 500, 100, arm_servo_angles[1], 2, 1)
            elif buttons[2] == 1 and buttons[7] == 1:
                arm_servo_angles[1] = arm_servos.servo_control(8, 500, 100, arm_servo_angles[1], -2, 1)
            
            if hats[0][0] == 1 and buttons[7] == 1:
                arm_servo_angles[2] = arm_servos.servo_control(9, 500, 100, arm_servo_angles[2], 2, 1)
            elif hats[0][0] == -1 and buttons[7] == 1:
                arm_servo_angles[2] = arm_servos.servo_control(9, 500, 100, arm_servo_angles[2], -2, 1)

            # ========================
            # 4. 救助機構制御 (DC 2 + サーボ 2)
            # ========================
            if buttons[7] == 1:
                rescue_motor.motor_control(4, 21, max_pwm, forward=True)
            elif buttons[5] == 1:
                rescue_motor.motor_control(4, 21, max_pwm, forward=False)
            else:
                rescue_motor.motor_control(4, 21, 0)
            
            if buttons[6] == 1:
                rescue_motor.motor_control(5, 23, max_pwm, forward=True)
            elif buttons[4] == 1:
                rescue_motor.motor_control(5, 23, max_pwm, forward=False)
            else:
                rescue_motor.motor_control(5, 23, 0)
            
            rescue_motor.motor_control(6, 29, 0)

            if hats and hats[0][1] != 0:
                rescue_servo_angles[0] = rescue_servos.servo_hat_control(10, 478, 150, rescue_servo_angles[0], 2, [hats[0][1], hats[0][1]])
                rescue_servo_angles[1] = rescue_servos.servo_hat_control(11, 418, 100, rescue_servo_angles[1], -2, [hats[0][1], hats[0][1]])

            drop_servo_angle = drop_servo.servo_buttons_control(12, 500, 100, drop_servo_angle, 2, [buttons[10], buttons[11]])
            camera_servo_angle = camera_servo.servo_hat_control(13, 500, 100, camera_servo_angle, 2, [hats[0][0], hats[0][0]])
            
            time.sleep(0.01)

    except KeyboardInterrupt:
        print("\nキーボード中断：終了します。")
    except OSError as e:
        print(f"通信エラー：{e}")
    finally:
        print("リソースを解放しています...")
        auto_stop_event.set()
        
        stop_event.set()
        listener_thread.join()
        
        omni_drive.stop()
        for pin in arm_dc_pins:
            arm_motors.motor_control(pin['pca'], pin['gpio'], 0)
        
        try:
            import Jetson.GPIO as GPIO
            GPIO.cleanup()
        except:
            pass
            
        comm.close()
        print("終了。")

if __name__ == "__main__":
    run()