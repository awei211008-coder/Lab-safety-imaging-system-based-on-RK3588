# 摄像头1线程，执行 YOLO 检测、安全违规判断、危险传感器检测

import cv2
import time
from PySide6.QtCore import QThread, Signal

from rknn import YoloViaRknnModel, CLASSES


class SafeCameraThread(QThread):
    frame_signal = Signal(object)        # 向 UI 线程发送实时图像帧
    message_signal = Signal(str)         # 向 UI 线程发送系统运行信息

    # 不再发送本地图片路径，而是直接发送图像帧和文件名
    violation_picture_signal = Signal(object, str)   # frame, file_name
    danger_picture_signal = Signal(object, str)      # frame, file_name

    # 语音播报信号：只发送语音文件编号，不发送中文文字，避免 espeak 读出 Chinese letter
    voice_signal = Signal(str)

    def __init__(self):
        super().__init__()

        # 设置摄像头索引，以及设置摄像头的视频编码格式，即 MJPG
        self.cap = cv2.VideoCapture(23, cv2.CAP_V4L2)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*'MJPG'))
        # 设置摄像头分辨率以及帧率
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.cap.set(cv2.CAP_PROP_FPS, 30)

        # 防止连续重复触发，单位：秒
        self.violation_save_interval = 10
        self.last_violation_save_time_dict = {}

        # 烟雾传感器 GPIO3_A5 = 101，火焰传感器 GPIO3_B1 = 105
        self.GPIO_SMOKE = 101
        self.GPIO_FLAME = 105

        # 烟雾和火焰传感器均为低电平触发：超过阈值时输出 0
        self.smoke_active_value = 0
        self.flame_active_value = 0

        # 防止危险情况连续重复触发，单位：秒
        self.danger_save_interval = 10
        self.last_danger_save_time_dict = {
            "fire": 0,
            "smoke": 0
        }

        # 线程运行标志位
        self.running = True

        # YOLO 模型初始化
        self.my_rknn = None

        # FPS 计算
        self.prev_time = time.time()
        self.fps = 0

        # 正常类别，最终用绿色显示
        self.normal_classes = [
            "Gloves",
            "Googles",
            "Head Mask",
            "Lab Coat",
            "Mask"
        ]

        # 违规类别，最终用红色显示
        self.alarm_classes = [
            "Drinking",
            "Eating",
            "No Gloves",
            "No Head Mask",
            "No Lab coat",
            "No Mask",
            "No googles"
        ]

        # 所有需要连续帧判断的类别
        self.status_classes = self.normal_classes + self.alarm_classes

        # 每个类别的连续检测次数
        self.status_count_dict = {}
        for class_name in self.status_classes:
            self.status_count_dict[class_name] = 0

        # 连续多少帧才确认结果
        self.status_frame_threshold = 10

        # 当前确认后的正常状态和违规状态
        self.current_normal_list = []
        self.current_alarm_list = []

        # 违规语音文件编号。
        # 注意：这里不再保存中文播报文字，而是保存音频文件名的 key。
        # 例如 No Mask 对应 /home/elf/SmartCamera/voice/no_mask.wav
        self.violation_voice_key_dict = {
            "No Mask": "no_mask",
            "No Gloves": "no_gloves",
            "No Head Mask": "no_head_mask",
            "No Lab coat": "no_labcoat",
            "No googles": "no_goggles",
            "Drinking": "drinking",
            "Eating": "eating"
        }

    def run(self):
        # YOLO 模型初始化
        self.my_rknn = YoloViaRknnModel()

        # 摄像头如果打开失败，那么直接结束当前线程
        if not self.cap.isOpened():
            self.cap.release()
            self.message_signal.emit("摄像头1打开失败！线程即将结束！")
            return

        self.message_signal.emit("摄像头1打开成功！")

        while self.running:
            ret, frame = self.cap.read()
            if not ret:
                self.message_signal.emit("摄像头1读取画面失败，线程即将退出！")
                break

            # 1、对摄像头捕获到的图像帧进行处理
            frame = cv2.flip(frame, 1)             # 画面镜像
            frame_copy = frame.copy()              # 复制原始图像，后续操作都在这个上面进行

            # 2、调用 RKNN 模型对图像进行推理
            frame_copy = self.my_rknn.process(frame_copy)

            # 3、根据 YOLO 检测结果做连续帧判断
            self.func_updateDetectStatus()

            # 4、把最终判断结果画在图像左侧
            frame_copy = self.func_drawDetectStatus(frame_copy)

            # UI 界面显示 FPS
            now = time.time()
            self.fps = 1 / (now - self.prev_time)
            self.prev_time = now
            cv2.putText(frame_copy, f"FPS: {int(self.fps)}", (500, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 0), 2)

            # 5、检测火焰和烟雾传感器，触发后直接显示缩略图并上传，不落地保存
            self.func_checkDangerSensor(frame_copy)

            # 6、如果确认存在违规行为，则直接显示缩略图并上传，不落地保存
            self.func_handleViolationFrame(frame_copy)

            # 7、发送图像帧到 UI 界面进行显示
            self.frame_signal.emit(frame_copy)

        self.cap.release()

        if self.my_rknn is not None:
            self.my_rknn.release()
            self.my_rknn = None

    def stop(self):
        self.running = False

    def func_readGpioValue(self, gpio_number):
        gpio_value_path = f"/sys/class/gpio/gpio{gpio_number}/value"

        try:
            with open(gpio_value_path, "r") as file:
                return int(file.read().strip())
        except Exception as e:
            self.message_signal.emit(f"读取 GPIO{gpio_number} 失败：{e}")
            # 读取失败时按安全状态处理，避免误触发
            return 1

    def func_checkDangerSensor(self, frame):
        # 火焰和烟雾传感器均为低电平触发
        smoke_value = self.func_readGpioValue(self.GPIO_SMOKE)
        flame_value = self.func_readGpioValue(self.GPIO_FLAME)

        if flame_value == self.flame_active_value:
            self.func_handleDangerFrame(frame, "fire")

        if smoke_value == self.smoke_active_value:
            self.func_handleDangerFrame(frame, "smoke")

    def func_handleDangerFrame(self, frame, danger_type):
        now = time.time()
        last_save_time = self.last_danger_save_time_dict.get(danger_type, 0)

        # 同一种危险情况短时间内不重复触发
        if now - last_save_time < self.danger_save_interval:
            return

        time_text = time.strftime("%Y%m%d_%H%M%S")

        if danger_type == "fire":
            file_name = f"danger_fire_{time_text}.jpg"
            danger_text = "明火"
            voice_key = "fire"
        elif danger_type == "smoke":
            file_name = f"danger_smoke_{time_text}.jpg"
            danger_text = "烟雾"
            voice_key = "smoke"
        else:
            file_name = f"danger_unknown_{time_text}.jpg"
            danger_text = "未知危险"
            voice_key = "danger"

        self.last_danger_save_time_dict[danger_type] = now

        self.message_signal.emit(
            f"检测到{danger_text}危险情况，正在显示缩略图并上传云端：{file_name}"
        )

        # 发给主界面：显示缩略图 + 内存上传云端
        self.danger_picture_signal.emit(frame.copy(), file_name)

        # 语音播报：只发送语音文件编号，不发送中文文字
        self.voice_signal.emit(voice_key)

    def func_updateDetectStatus(self):
        # 当前帧检测到的类别
        detected_class_set = set()

        if self.my_rknn.classes is not None:
            for class_id, score in zip(self.my_rknn.classes, self.my_rknn.scores):
                class_name = CLASSES[int(class_id)]

                if class_name in self.status_classes:
                    detected_class_set.add(class_name)

        # 清空上一帧确认结果
        self.current_normal_list = []
        self.current_alarm_list = []

        # 对每个类别进行连续帧计数
        for class_name in self.status_classes:
            if class_name in detected_class_set:
                self.status_count_dict[class_name] += 1
            else:
                self.status_count_dict[class_name] = 0

            # 达到连续帧阈值后，才作为最终结果显示
            if self.status_count_dict[class_name] >= self.status_frame_threshold:
                if class_name in self.normal_classes:
                    self.current_normal_list.append(class_name)
                elif class_name in self.alarm_classes:
                    self.current_alarm_list.append(class_name)

    def func_drawDetectStatus(self, frame):
        # 左侧显示起始位置
        x = 20
        y = 40
        line_height = 30

        # 先画标题
        cv2.putText(
            frame,
            "Detect Status",
            (x, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (255, 255, 255),
            2
        )

        y += line_height

        # 显示正常检测结果，绿色
        for class_name in self.current_normal_list:
            cv2.putText(
                frame,
                class_name,
                (x, y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (0, 255, 0),
                2
            )
            y += line_height

        # 显示违规检测结果，红色
        for class_name in self.current_alarm_list:
            cv2.putText(
                frame,
                class_name,
                (x, y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (0, 0, 255),
                2
            )
            y += line_height

        # 如果没有确认结果
        if len(self.current_normal_list) == 0 and len(self.current_alarm_list) == 0:
            cv2.putText(
                frame,
                "Detecting...",
                (x, y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (255, 255, 0),
                2
            )

        return frame

    def func_handleViolationFrame(self, frame):
        # 1、没有确认违规，不触发
        if len(self.current_alarm_list) == 0:
            return

        # 2、整理当前违规类别
        violation_names = sorted(set(self.current_alarm_list))

        # 3、生成违规类型字符串，用于文件名
        violation_key = "_".join([
            name.replace(" ", "") for name in violation_names
        ])

        # 4、防止同一种违规短时间内重复触发
        now = time.time()
        last_save_time = self.last_violation_save_time_dict.get(violation_key, 0)

        if now - last_save_time < self.violation_save_interval:
            return

        # 5、生成文件名，但不保存到本地
        time_text = time.strftime("%Y%m%d_%H%M%S")
        file_name = f"violation_{violation_key}_{time_text}.jpg"

        self.last_violation_save_time_dict[violation_key] = now

        self.message_signal.emit(
            f"检测到违规行为：{','.join(violation_names)}，正在显示缩略图并上传云端：{file_name}"
        )

        # 6、把违规图像帧发给主界面，主界面直接显示缩略图并上传云端
        self.violation_picture_signal.emit(frame.copy(), file_name)

        # 7、语音播报：只发送语音文件编号，不发送中文文字
        voice_key = self.func_getViolationVoiceKey(violation_names)
        self.voice_signal.emit(voice_key)

    def func_getViolationVoiceKey(self, violation_names):
        # 一个事件中可能同时出现多个违规。
        # 这里把多个语音文件编号用 + 拼起来，例如 no_mask+no_gloves。
        # 后续 SpeechThread 会按顺序播放这些本地音频文件。
        voice_key_list = []

        for class_name in violation_names:
            voice_key = self.violation_voice_key_dict.get(class_name)
            if voice_key is not None and voice_key not in voice_key_list:
                voice_key_list.append(voice_key)

        if len(voice_key_list) == 0:
            return "violation"

        return "+".join(voice_key_list)
