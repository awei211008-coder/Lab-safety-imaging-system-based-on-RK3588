# 摄像头2的线程，执行手势识别录像以及拍照

import os
import cv2
import time
import subprocess
import mediapipe as mp
from datetime import datetime
from PySide6.QtCore import QThread, Signal


# 手势识别部分的摄像头线程
class GestureCameraThread(QThread):
    frame_signal = Signal(object)    # 向UI线程发送图像帧
    message_signal = Signal(str)     # 向UI线程发送系统运行信息
    picture_signal = Signal(str)     # 向UI线程发送截图路径

    def __init__(self):
        super().__init__()

        # 设置摄像头索引，以及设置摄像头的视频编码格式，即 MJPG
        self.cap = cv2.VideoCapture(21, cv2.CAP_V4L2)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*'MJPG'))
        # 设置摄像头分辨率以及帧率
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH,640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
        self.cap.set(cv2.CAP_PROP_FPS,30)

        # 手部检测器的初始化
        self.mp_hands = mp.solutions.hands
        self.hands = self.mp_hands.Hands(
            static_image_mode=False,
            max_num_hands=1,
            min_detection_confidence=0.6,
            min_tracking_confidence=0.6
        )
        self.mp_draw = mp.solutions.drawing_utils

        # 线程运行标志位
        self.running = True

        # FPS 计算
        self.prev_time = time.time()
        self.fps = 0

        # 连续帧判定
        self.last_gesture = "NO HAND"  # 记录上一帧的手势
        self.gesture_count = 0         # 记录同一个手势识别到了多少帧
        self.last_trigger_time = 0     # 记录上一次手势触发的时间
        self.wait_hand_release = False # 触发一次后，必须松手或变成 UNKNOWN 后才能再次触发

        # 记录系统当前的状态 IDLE -- 空闲，也就是没有录像  RECORD -- 录像，也就是正在进行录像
        self.current_state = "IDLE"

        # ffmpeg
        self.ffmpeg_process = None

        # 控制灯光
        self.GPIO_LIGHT = 107          # GPIO3_B3
        self.light_state = "close"     # 灯光状态

        # 暂停线程，用于回放模式的时候线程暂停
        self.pauseFlag = False
        
    def run(self):
        # 摄像头如果打开失败，那么则直接结束当前线程
        if not self.cap.isOpened():
            self.hands.close()       # 关闭手部检测器
            self.cap.release()       # 关闭摄像头
            self.message_signal.emit("摄像头2打开失败！线程即将结束！")
            return
            
        self.message_signal.emit("摄像头2打开成功！")
        
        while self.running:
            # 当线程暂停时，在这里空转即可
            if self.pauseFlag:
                time.sleep(0.05)
                continue

            ret, frame = self.cap.read()
            if not ret:
                self.message_signal.emit("摄像头2读取画面失败，线程即将退出！")
                break
                
            # 1、对摄像头捕获到的图像帧进行处理
            frame = cv2.flip(frame,1)                      # 画面镜像
            frame_copy = frame.copy()                              # 复制原始图像，后续的操作都在这个上面进行
            rgb = cv2.cvtColor(frame_copy, cv2.COLOR_BGR2RGB)      # BGR --> RGB
            results = self.hands.process(rgb)                      # 调用手部模型处理图片
                
            # 2、调用手部检测模型对图像进行手部关键点的检测
            gesture = "NO HAND"
            if results.multi_hand_landmarks:  # type: ignore
                # 直接取第一只手（因为最多只有1只）
                hand_landmarks = results.multi_hand_landmarks[0]    # type: ignore
                # 绘制手部关键点以及连线
                self.mp_draw.draw_landmarks(
                    frame_copy,
                    hand_landmarks,
                    self.mp_hands.HAND_CONNECTIONS,
                )
                # 对手势进行检测，获得的应该就是当前帧判断出来的手势结果
                gesture = self.func_recognizeGesture(hand_landmarks)                
                
            # 3、对识别到的手势进行多帧判断，只有连续多帧识别到同一个手势并且超出冷却时间，才进行响应
            # 3.1. NO HAND 不触发功能，同时解除手势锁
            if gesture == "NO HAND":
                self.last_gesture = "NO HAND"
                self.gesture_count = 0
                self.wait_hand_release = False

            # 3.2. UNKNOWN 不触发功能，同时解除手势锁
            elif gesture == "UNKNOWN":
                self.last_gesture = "UNKNOWN"
                self.gesture_count = 0
                self.wait_hand_release = False

            # 3.3. 正常手势累计稳定帧数
            else:
                # 上一次手势已经触发后，如果手还没有松开，则不再重复触发
                if self.wait_hand_release:
                    self.last_gesture = gesture
                    self.gesture_count = 0
                else:
                    if gesture == self.last_gesture:
                        self.gesture_count += 1
                    else:
                        self.last_gesture = gesture
                        self.gesture_count = 1

                    # 3.4. 满足稳定帧数，并且当前手势过了冷却时间
                    current_time = time.time()
                    if self.gesture_count >= 15 and (current_time - self.last_trigger_time) > 3:
                        if gesture == "V" and self.current_state == "IDLE":
                            # 这里执行 开始录像 的功能
                            self.func_startRecord()
                            self.message_signal.emit("有效手势：V，正在开启视频录制！")
                            self.current_state = "RECORD"
                            self.last_trigger_time = time.time()
                            self.func_lockGesture()

                        elif gesture == "V" and self.current_state == "RECORD":
                            # 这里执行 结束录像 的功能
                            self.message_signal.emit("有效手势：V，正在结束视频录制！")
                            self.current_state = "IDLE"
                            self.func_lockGesture()
                            self.func_stopRecord()
                            self.last_trigger_time = time.time()

                        elif gesture == "FIST" and self.light_state == "close":
                            # 这里执行 打开灯光 的功能
                            self.func_openLight()
                            self.message_signal.emit("有效手势：FIST，正在打开灯光！")
                            self.light_state = "open"
                            self.last_trigger_time = time.time()
                            self.func_lockGesture()

                        elif gesture == "FIST" and self.light_state == "open":
                            # 这里执行 关闭灯光 的功能
                            self.func_closeLight()
                            self.message_signal.emit("有效手势：FIST，正在关闭灯光！")
                            self.light_state = "close"
                            self.last_trigger_time = time.time()
                            self.func_lockGesture()

                        elif gesture == "PALM":
                            # 这里执行 截屏 的功能
                            self.message_signal.emit("有效手势：PALM，正在截取摄像头画面！")
                            self.func_captureImage(frame)
                            self.last_trigger_time = time.time()
                            self.func_lockGesture()
                
            # 4、检查当前状态是否为正在录制，如果是的话，就将帧送入录制队列
            if self.current_state == "RECORD" and self.ffmpeg_process is not None:
                try:
                    if self.ffmpeg_process.stdin:
                        self.ffmpeg_process.stdin.write(frame.tobytes())
                except Exception as e:
                    self.message_signal.emit(f"录像写入失败：{e}")
                    self.current_state = "IDLE"
                    self.func_stopRecord()
                
            # 5、计算 FPS 以及 UI 界面信息显示
            now = time.time()
            self.fps = 1 / (now - self.prev_time)
            self.prev_time = now 
            
            # UI 界面显示识别到的手势
            cv2.putText(frame_copy, f"Gesture: {gesture}", (20, 50),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)            
            
            # UI 界面显示系统当前录制状态
            state_color = (0, 255, 0)  # 绿色，表示空闲
            if self.current_state == "RECORD":
                state_color = (0, 0, 255)  # 红色，表示正在录像

                # 右上角显示 REC 红点
                cv2.circle(frame_copy, (600, 40), 10, (0, 0, 255), -1)
                cv2.putText(frame_copy, "REC", (530, 50),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)

            cv2.putText(frame_copy, f"State: {self.current_state}", (20, 90),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, state_color, 2)            
            
            # UI 界面显示灯光状态
            light_text = "ON" if self.light_state == "open" else "OFF"
            light_color = (0, 255, 255) if self.light_state == "open" else (180, 180, 180)

            cv2.putText(frame_copy, f"Light: {light_text}", (20, 130),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, light_color, 2)

            # UI 界面显示 FPS
            cv2.putText(frame_copy, f"FPS: {int(self.fps)}", (20, 170),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 0),2)

            # 6、发送图像帧到 UI 界面进行显示
            self.frame_signal.emit(frame_copy)                
            
        if self.current_state == "RECORD":
            self.func_stopRecord()
        self.cap.release()
        self.hands.close()
        
    def stop(self):
        self.running = False

    def func_lockGesture(self):
        # 手势触发一次后进行锁定，必须松手或变成 UNKNOWN 后才能再次触发
        self.wait_hand_release = True
        self.last_gesture = "NO HAND"
        self.gesture_count = 0
        
    @staticmethod
    def func_isFingerUP(landmarks, tip_id, pip_id):
        # 判断普通手指是否伸出
        tip_y = landmarks[tip_id].y
        pip_y = landmarks[pip_id].y
        return 1 if tip_y < pip_y else 0

    @staticmethod
    def func_isThumbUP(landmarks):
        # 判断拇指是否伸出
        thumb_tip_x = landmarks[4].x
        thumb_ip_x = landmarks[3].x
        return 1 if thumb_tip_x < thumb_ip_x else 0

    def func_recognizeGesture(self,hand_landmarks):
        landmarks = hand_landmarks.landmark
        # 五根手指状态
        thumb = self.func_isThumbUP(landmarks)
        index = self.func_isFingerUP(landmarks, 8, 6)
        middle = self.func_isFingerUP(landmarks, 12, 10)
        ring = self.func_isFingerUP(landmarks, 16, 14)
        pinky = self.func_isFingerUP(landmarks, 20, 18)
        fingers = [thumb, index, middle, ring, pinky]

        if fingers == [1, 1, 1, 1, 1]:
            # 五指全伸出，代表的功能：截屏
            return "PALM"
        elif fingers == [0, 0, 0, 0, 0]:
            # 五指握拳，代表的功能：打开灯光/关闭灯光
            return "FIST"
        elif fingers == [0, 1, 1, 0, 0]:
            # V 型手势，代表的功能：开始录制/结束录制
            return "V"
        else:
            return "UNKNOWN"

    def func_startRecord(self):
        # 生成文件名
        os.makedirs("/home/elf/SmartCamera/video", exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        video_path = f"/home/elf/SmartCamera/video/video_{timestamp}.mp4"

        # 构建 ffmpeg 命令（使用 RK3588 硬编码）
        cmd = [
            'ffmpeg',
            '-y',
            # 减少缓存，降低退出时卡住概率
            '-fflags', 'nobuffer',
            # ---------- 视频输入：OpenCV stdin ----------
            '-thread_queue_size', '1024',
            '-f', 'rawvideo',
            '-vcodec', 'rawvideo',
            '-pix_fmt', 'bgr24',
            '-s', '640x480',
            '-r', '30',
            '-i', '-',
            # ---------- 音频输入：板载麦克风 ----------
            '-thread_queue_size', '1024',
            '-f', 'alsa',
            '-acodec', 'pcm_s16le',
            '-ar', '44100'
            '-ac', '2',
            '-i', 'hw:rockchipnau8822,0',
            # ---------- 指定使用哪一路音视频 ----------
            '-map', '0:v:0',
            '-map', '1:a:0',
            # ---------- 视频编码：RK3588 硬编码 ----------
            '-c:v', 'h264_rkmpp',
            '-b:v', '2M',
            '-pix_fmt', 'yuv420p',
            # ---------- 音频编码 ----------
            '-c:a', 'aac',
            '-b:a', '128k',
            '-ar', '44100',
            '-ac', '2',
            # 关键：当视频 stdin 结束时，音频也一起结束
            '-shortest',
            # ---------- 输出 ----------
            video_path
        ]

        self.ffmpeg_process = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )

    def func_stopRecord(self):
        if self.ffmpeg_process is None:
            return

        process = self.ffmpeg_process
        self.ffmpeg_process = None

        try:
            if process.stdin:
                process.stdin.close()
        except Exception as e:
            self.message_signal.emit(f"关闭录像输入失败：{e}")

        try:
            # 同步等待 ffmpeg 正常收尾，优先保证视频文件完整
            process.wait()
            self.message_signal.emit("视频录制已结束！")
        except Exception as e:
            self.message_signal.emit(f"ffmpeg 结束异常：{e}")
    
    def func_captureImage(self, frame):
        # 生成文件名：capture_20260521_175812.jpg
        os.makedirs("/home/elf/SmartCamera/screenshot", exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        
        filename = f"capture_{timestamp}.jpg"
        filepath = os.path.join("/home/elf/SmartCamera/screenshot", filename)

        # 保存
        ok = cv2.imwrite(filepath,frame)

        if ok:
            self.message_signal.emit("截图保存成功！")
            self.picture_signal.emit(filepath)          # 把截图路径发给主界面
        else:
            self.message_signal.emit("截图保存失败！")

    def func_openLight(self):
        try:
            with open(f"/sys/class/gpio/gpio{self.GPIO_LIGHT}/value", "w") as f:
                f.write("1")
        except Exception as e:
            self.message_signal.emit(f"灯光打开失败：{e}")

    def func_closeLight(self):
        try:
            with open(f"/sys/class/gpio/gpio{self.GPIO_LIGHT}/value", "w") as f:
                f.write("0")
        except Exception as e:
            self.message_signal.emit(f"灯光关闭失败：{e}")

    def func_pauseThread(self):
        self.pauseFlag = True

        if self.current_state == "RECORD":
            self.func_stopRecord()
            self.current_state = "IDLE"
            self.message_signal.emit("进入回放模式，已结束录制！")

        self.last_gesture = "NO HAND"
        self.gesture_count = 0
        self.wait_hand_release = False

    def func_resumeThread(self):
        self.prev_time = time.time()
        self.last_gesture = "NO HAND"
        self.gesture_count = 0
        self.wait_hand_release = False
        self.pauseFlag = False

