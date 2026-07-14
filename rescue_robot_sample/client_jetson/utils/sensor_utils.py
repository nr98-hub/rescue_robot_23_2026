import Jetson.GPIO as GPIO
import time

class UltrasonicSensor():
    def __init__(self, TRIG, ECHO):
        self.__TRIG = TRIG 
        self.__ECHO = ECHO 
        GPIO.setwarnings(False)
        GPIO.setmode(GPIO.BOARD) # 物理ピン番号で指定
        GPIO.setup(self.__TRIG,GPIO.OUT)
        GPIO.setup(self.__ECHO,GPIO.IN)

    def getDistance(self):
        GPIO.output(self.__TRIG, GPIO.LOW)
        # TRIG = HIGH
        GPIO.output(self.__TRIG, True)
        # 0.01ms後に TRIG = LOW
        time.sleep(0.00001)        
        GPIO.output(self.__TRIG, False)

        signaloff=0
        signalon=0
        # 発射時間
        while GPIO.input(self.__ECHO) == 0:
            signaloff = time.time()
        # 到着時間
        while GPIO.input(self.__ECHO) == 1:
            signalon = time.time()
        # 距離計算
        return (signalon - signaloff) * 17000

    def __del__(self):
        GPIO.cleanup()