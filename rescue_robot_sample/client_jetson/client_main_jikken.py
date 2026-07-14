from .client_comm import ClientComm, take_controller
from .motor_control import (
    pwm_setup, 
    DCMotor, 
    ServoMotor, 
    OmniControl, 
    StepperMotor
)
from .automatic_yolo import semi_auto_run
import time
import threading

def run():
    # ========================
    # 1. 初期設定・ピン割り当て
    # ========================
    
    press_count = 0
    previous_button_state = 0  # 前回のボタン状態（0: 離してる，1: 押してる）

    # --- PWM 設定 ---
    max_pwm = 4095
    late_pwm = int(4095 * 0.3)  # 低速用

    # --- サーボ初期角度 ---
    # アーム用サーボ
    arm_servo_angles = [300, 300]       # PCA 7, 8
    # 救助用サーボ
    rescue_servo_angles = [100, 398]    # PCA 9, 10

    # --- 通信設定 ---
    host = '192.168.6.100'
    port = 5000
    comm = ClientComm(host, port)

    # --- ハードウェア初期化 ---
    pwm = pwm_setup()
    
    # 1. 足回り (オムニ 4 輪)
    # PCA: 0-3 (PWM), GPIO: 11, 13, 15, 16 (方向)
    omni_pins = {
        'fl': {'pca': 0, 'gpio': 11},
        'fr': {'pca': 1, 'gpio': 13},
        'rl': {'pca': 2, 'gpio': 15},
        'rr': {'pca': 3, 'gpio': 16}
    }
    omni_drive = OmniControl(pwm, omni_pins, wheel_type='4wheel')

    # 2. アーム (ステッパー 3 個 + サーボ 2 個)
    # ステッパーは GPIO 直接制御 (Step, Dir)
    # 例：GPIO 29, 31, 33 (Step), 35, 37, 40 (Dir)
    arm_steppers = [
        StepperMotor(step_pin=29, dir_pin=35, steps_per_rev=200),
        StepperMotor(step_pin=31, dir_pin=37, steps_per_rev=200),
        StepperMotor(step_pin=33, dir_pin=40, steps_per_rev=200)
    ]
    arm_servos = ServoMotor(pwm)
    for i, pin in enumerate([7, 8]):
        arm_servos.setup(pin, arm_servo_angles[i])

    # 3. 救助機構 (DC 3 個 + サーボ 2 個)
    # DC: PCA 4-6 (PWM), GPIO 18, 22, 24 (方向)
    rescue_motor = DCMotor(pwm)
    for i in range(4, 7):
        rescue_motor.pca_setup(i)
    for i in [18, 22, 24]:
        rescue_motor.gpio_setup(i)
    
    rescue_servos = ServoMotor(pwm)
    for i, pin in enumerate([9, 10]):
        rescue_servos.setup(pin, rescue_servo_angles[i])

    # ========================
    # 2. 制御ループ用変数
    # ========================
    # ステッパーの連続動作制御用（スレッド洪水防止）
    stepper_last_move_time = [0.0, 0.0, 0.0]
    stepper_move_interval = 0.05  # 50ms ごとにステップ送信

    try:
        # 通信スレッド開始
        listener_thread, stop_event, state, lock = comm.start_command_listener()

        while True:
            # コントローラー入力取得
            buttons, axes, hats = take_controller(state, lock=lock, debug=False)
            current_buttons_state = buttons[6]
            if previous_button_state == 0 and current_buttons_state == 1:
                press_count += 1

            if len(buttons) > 7 and buttons[7] == 1:
                    print("🚨 緊急停止！")
                    omni_drive.stop()
                    for motor in arm_steppers:
                        motor.stop()
                    rescue_motor.all_stop([18, 22, 24])
                    time.sleep(0.5)  # チャタリング防止
                    continue

            if press_count % 2 == 1:
                # semi_auto_run()
                if not hasattr(run, 'auto_thread') or not run.auto_thread.is_alive():
                    run.auto_thread = threading.Thread(target=semi_auto_run)
                    run.auto_thread.start()
            else:

                # ========================
                # 3. 足回り制御 (オムニ 4 輪)
                # ========================
                # 左スティック：移動 (X=左右，Y=前後)
                # 右スティック：旋回 (X=回転)
                vx = -axes[1] if len(axes) > 1 else 0.0  # 前後
                vy = axes[0] if len(axes) > 0 else 0.0   # 左右
                vz = axes[2] if len(axes) > 2 else 0.0   # 旋回

                # デッドゾーン処理（微小入力カット）
                dead_zone = 0.15
                vx = vx if abs(vx) > dead_zone else 0.0
                vy = vy if abs(vy) > dead_zone else 0.0
                vz = vz if abs(vz) > dead_zone else 0.0

                omni_drive.drive(vx, vy, vz)

                # ========================
                # 4. アーム制御 (ステッパー 3 + サーボ 2)
                # ========================
                # ボタン割り当て例：
                # Btn 0, 1: ステッパー 1 (J1) 上下
                # Btn 2, 3: ステッパー 2 (J2) 上下
                # Btn 4, 5: ステッパー 3 (J3) 上下
                # Btn 8, 9: アームサーボ 1, 2
                
                current_time = time.time()

                for i in range(3):
                    # ボタン割り当て (例：0/1, 2/3, 4/5)
                    btn_up = buttons[i * 2] if len(buttons) > i * 2 else 0
                    btn_down = buttons[i * 2 + 1] if len(buttons) > i * 2 + 1 else 0
                    
                    # 連続動作制御（スレッド生成制限）
                    if (btn_up or btn_down) and (current_time - stepper_last_move_time[i] > stepper_move_interval):
                        direction = 1 if btn_up else -1
                        # 非同期でステップ送 (速度は適宜調整)
                        arm_steppers[i].step(10 * direction, speed=200.0, blocking=False)
                        stepper_last_move_time[i] = current_time
                    elif not (btn_up or btn_down):
                        # ボタン離したら停止
                        arm_steppers[i].stop()

                # アームサーボ制御 (ボタン押し続けで角度変更)
                # Btn 8: サーボ 1 +, Btn 9: サーボ 1 -
                # Btn 10: サーボ 2 +, Btn 11: サーボ 2 -
                if len(buttons) > 11:
                    arm_servo_angles[0] = arm_servos.servo_buttons_control(
                        7, 500, 100, arm_servo_angles[0], 2, [buttons[8], buttons[9]]
                    )
                    arm_servo_angles[1] = arm_servos.servo_buttons_control(
                        8, 500, 100, arm_servo_angles[1], 2, [buttons[10], buttons[11]]
                    )

                # ========================
                # 5. 救助機構制御 (DC 3 + サーボ 2)
                # ========================
                # DC モーター制御 (例：十字キーまたはトリガー)
                # Btn 12: 正転，Btn 13: 逆転 (全モーター同時)
                # または個別制御が必要な場合はピンを分ける
                if len(buttons) > 13:
                    if buttons[12]:
                        # 全モーター正転
                        for i in range(3):
                            rescue_motor.motor_control(4 + i, 18 + (i * 2), max_pwm, forward=True)
                    elif buttons[13]:
                        # 全モーター逆転
                        for i in range(3):
                            rescue_motor.motor_control(4 + i, 18 + (i * 2), max_pwm, forward=False)
                    else:
                        # 停止
                        for i in range(3):
                            rescue_motor.motor_control(4 + i, 18 + (i * 2), 0)

                # 救助サーボ制御 (HAT またはボタン)
                if hats and hats[0][1] != 0:
                    rescue_servo_angles[0] = rescue_servos.servo_hat_control(9, 478, 150, rescue_servo_angles[0], 2, [hats[0][1], hats[0][1]])
                    rescue_servo_angles[1] = rescue_servos.servo_hat_control(6, 418, 100, rescue_servo_angles[1], -2, [hats[0][1], hats[0][1]])
                
                # if len(buttons) > 15:
                #     rescue_servo_angles[1] = rescue_servos.servo_buttons_control(
                #         10, 450, 150, rescue_servo_angles[1], 2, [buttons[14], buttons[15]]
                #     )

                # ループ速度調整
                # time.sleep(0.01)
            previous_button_state = current_buttons_state
            time.sleep(0.01)

    except KeyboardInterrupt:
        print("\nキーボード中断：終了します。")

    except OSError as e:
        print(f"通信エラー：{e}")

    finally:
        # ========================
        # 6. クリーンアップ
        # ========================
        print("リソースを解放しています...")
        stop_event.set()
        listener_thread.join()
        
        omni_drive.cleanup()
        for motor in arm_steppers:
            motor.cleanup()
        
        # GPIO 全体のクリーンアップ（重複に注意）
        # 各クラス内で cleanup を呼んでいるが、念のため全体も
        try:
            import Jetson.GPIO as GPIO
            GPIO.cleanup()
        except:
            pass
            
        comm.close()
        print("終了完了。")

if __name__ == "__main__":
    run()