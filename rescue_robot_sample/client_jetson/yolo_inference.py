from ultralytics import YOLO
import cv2
import base64

class YOLOInference:
    def __init__(self, model_path="best_2.pt"):
        """
        YOLOv8 モデルをロード
        """
        self.model = YOLO(model_path)
        print(f"[YoloInference] Loaded model {model_path}")

    def run_inference(self, frame):
        """
        フレームを推論して結果をdictで返す
        """
        results = self.model(frame, stream=False)[0]  # バッチ0
        output = []

        for r in results.boxes.xyxy:
            x1, y1, x2, y2 = map(float, r)
            output.append({
                "x1": x1, "y1": y1, "x2": x2, "y2": y2
            })

        # クラス・信頼度
        if hasattr(results, 'boxes') and hasattr(results.boxes, 'cls'):
            classes = results.boxes.cls.tolist()
            confs = results.boxes.conf.tolist()
            for i, det in enumerate(output):
                det["class"] = int(classes[i])
                det["conf"] = float(confs[i])

        return output

    def encodeframe(self, frame):
        """
        フレームをJPEG圧縮してbase64文字列に変換
        """
        buffer = cv2.imencode('.jpg', frame)
        jpg_as_text = base64.b64encode(buffer).decode('utf-8')
        return jpg_as_text

