import os
import glob
import time

import cv2
from PySide6.QtCore import Qt, QTimer, QDateTime
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QTextEdit,
    QVBoxLayout,
    QWidget
)
from PySide6.QtCore import QUrl
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QStackedWidget, QSizePolicy

from camera2 import GestureCameraThread
from camera1 import SafeCameraThread
from button import ButtonThread
from export import ExportThread, DeleteThread, CloudFrameUploadThread, SpeechThread


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("实验室安全影像系统")
        self.setFixedSize(1000, 680)
        self.func_initUI()
        QTimer.singleShot(100, self.func_showLatestPicture)
        self.func_addSystemLog("系统正在启动，请稍候...")

        # 展示视频需要的变量
        self.video_list = []
        self.current_video_index = -1
        self.current_video_path = None
        # 展示图片需要的变量
        self.picture_list = []
        self.current_picture_index = -1
        self.current_picture_path = None

        self.camera2_mode = "label"   # 标志摄像头界面显示摄像头还是回放  "label" 显示默认提示页面  "video" 显示视频播放页面  "picture" 显示图片页面

        self.camera2_wait_first_frame = False
        self.ui_camera2_videoWidget.videoSink().videoFrameChanged.connect(self.func_camera2_firstFrameArrived)

        # ================= 时间刷新定时器 =================
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.func_updateTime)
        self.timer.start(1000)
        self.func_updateTime()

        # ================= 摄像头1画面 =================
        self.camera1_thread = SafeCameraThread()
        self.camera1_thread.frame_signal.connect(self.func_updateImage1)
        self.camera1_thread.message_signal.connect(self.func_addSystemLog)
        self.camera1_thread.violation_picture_signal.connect(self.func_handleViolationPicture)
        self.camera1_thread.danger_picture_signal.connect(self.func_handleDangerPicture)
        self.camera1_thread.voice_signal.connect(self.func_playWarningVoice)
        self.camera1_thread.start()
        self.func_addSystemLog("摄像头1初始化完成！")

        # ================= 摄像头2画面 =================
        self.camera2_thread = GestureCameraThread()
        self.camera2_thread.frame_signal.connect(self.func_updateImage2)
        self.camera2_thread.message_signal.connect(self.func_addSystemLog)
        self.camera2_thread.picture_signal.connect(self.func_handleCamera2Picture)
        self.camera2_thread.start()
        self.func_addSystemLog("摄像头2初始化完成！")

        # ================= 按键线程 =================
        self.button_thread = ButtonThread()
        self.button_thread.signal_buttonPressed.connect(self.func_handleButtonPressed)
        self.button_thread.signal_message.connect(self.func_addSystemLog)
        self.button_thread.start()
        self.func_addSystemLog("外接按键监听已启动！")

        # ================= 上传/删除线程 =================
        self.export_thread = None          # 手动上传线程
        self.delete_thread = None          # 手动删除线程
        self.cloud_upload_thread_list = [] # 违规/危险图像自动上传线程列表，防止线程对象被回收
        self.speech_thread_list = []       # 语音播报线程列表，防止线程对象被回收

        # 违规/危险事件本地只保留一张最新图，用于缩略图刷新
        self.latest_alarm_dir = "/home/elf/SmartCamera/latest"
        self.latest_alarm_path = os.path.join(self.latest_alarm_dir, "latest_alarm.jpg")

        # 语音播报冷却，防止传感器持续触发时连续播放
        self.last_voice_time_dict = {}
        self.voice_interval = getattr(self.camera1_thread, "danger_save_interval", 10)

    def closeEvent(self, event):
        self.camera1_thread.stop()
        self.camera1_thread.wait()

        self.camera2_thread.stop()
        self.camera2_thread.wait()

        self.button_thread.stop()
        self.button_thread.wait()

        event.accept()

    def func_initUI(self):
        # =========================
        # 状态栏 / 时间栏
        # =========================
        self.ui_top_frame = QFrame()
        self.ui_top_frame.setFixedHeight(45)
        self.ui_top_frame.setStyleSheet("""
            QFrame{
                border: 1px solid #D8E1EC;
                border-radius: 12px;
            }
        """)

        self.ui_title_label = QLabel("Smart Camera")
        self.ui_title_label.setStyleSheet("""
            QLabel {
                font-size: 18px;
                font-weight: bold;
                color: #0F172A; 
                border: none;
                background: transparent;
            }
        """)
        self.ui_currentTime_label = QLabel()
        self.ui_currentTime_label.setStyleSheet("""
            QLabel {
                font-size: 18px;
                font-weight: bold;
                color: #475569;
                border: none;
                background: transparent;
            }
        """)
        self.ui_systemStatus_label = QLabel("系统就绪")
        self.ui_systemStatus_label.setStyleSheet("""
            QLabel {
                font-size: 18px;
                font-weight: bold;
                color: #16A34A;
                border: none;
                background: transparent;
            }
        """)

        hLayout1 = QHBoxLayout()
        hLayout1.addWidget(self.ui_title_label)
        hLayout1.addStretch()
        hLayout1.addWidget(self.ui_currentTime_label)
        hLayout1.addStretch()
        hLayout1.addWidget(self.ui_systemStatus_label)
        self.ui_top_frame.setLayout(hLayout1)

        # =========================
        # 摄像头画面：camera1
        # =========================
        self.ui_camera1_groupBox = QGroupBox("摄像头1")
        self.ui_camera1_groupBox.setFixedSize(480, 385)
        self.ui_camera1_groupBox.setStyleSheet("""
            QGroupBox {
                border: 1px solid #D7E0EC;
                border-radius: 10px;
                margin-top: 10px;
                font-size: 15px;
                font-weight: bold;
                color: #159947;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 5px;
            }
        """)
        self.ui_camera1_label = QLabel("摄像头1实时画面")
        self.ui_camera1_label.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.ui_camera1_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ui_camera1_label.setStyleSheet("""
            QLabel {
                background-color: #20242A;
                color: #DDE6F3;
                font-size: 22px;
                font-weight: bold;
                border: 1px solid #9AA7B7;
                border-radius: 8px;
            }
        """)

        vLayout1 = QVBoxLayout()
        vLayout1.addWidget(self.ui_camera1_label)
        self.ui_camera1_groupBox.setLayout(vLayout1)

        # =========================
        # 摄像头画面：camera2
        # QLabel 显示实时画面
        # QVideoWidget 播放 mp4
        # =========================
        self.ui_camera2_groupBox = QGroupBox("摄像头2")
        self.ui_camera2_groupBox.setFixedSize(480, 385)
        self.ui_camera2_groupBox.setStyleSheet("""
            QGroupBox {
                border: 1px solid #D7E0EC;
                border-radius: 10px;
                margin-top: 10px;
                font-size: 15px;
                font-weight: bold;
                color: #159947;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 5px;
            }
        """)

        self.ui_camera2_stackWidget = QStackedWidget()
        self.ui_camera2_stackWidget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.ui_camera2_label = QLabel("摄像头2实时画面")
        self.ui_camera2_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.ui_camera2_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ui_camera2_label.setStyleSheet("""
            QLabel {
                background-color: #20242A;
                color: #DDE6F3;
                font-size: 22px;
                font-weight: bold;
                border: 1px solid #9AA7B7;
                border-radius: 8px;
            }
        """)

        self.ui_camera2_videoWidget = QVideoWidget()
        self.ui_camera2_videoWidget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.ui_camera2_videoWidget.setStyleSheet("""
            QVideoWidget {
                background-color: #000000;
                border: 1px solid #9AA7B7;
                border-radius: 8px;
            }
        """)

        self.ui_camera2_stackWidget.addWidget(self.ui_camera2_label)
        self.ui_camera2_stackWidget.addWidget(self.ui_camera2_videoWidget)
        self.ui_camera2_stackWidget.setCurrentWidget(self.ui_camera2_label)    # 设置默认显示摄像头2实时画面

        vLayout5 = QVBoxLayout()
        vLayout5.addWidget(self.ui_camera2_stackWidget)
        self.ui_camera2_groupBox.setLayout(vLayout5)

        # 两个摄像头部分的总体布局
        hLayout2 = QHBoxLayout()
        hLayout2.addWidget(self.ui_camera1_groupBox)
        hLayout2.addStretch()
        hLayout2.addWidget(self.ui_camera2_groupBox)

        # 设置播放器以及音频输出
        self.ui_camera2_mediaPlayer = QMediaPlayer(self)
        self.ui_camera2_audioOutput = QAudioOutput(self)
        self.ui_camera2_mediaPlayer.setAudioOutput(self.ui_camera2_audioOutput)
        self.ui_camera2_mediaPlayer.setVideoOutput(self.ui_camera2_videoWidget)
        self.ui_camera2_audioOutput.setVolume(1.0)

        # =========================
        # 系统输出区
        # =========================
        self.ui_systemInfo_groupBox = QGroupBox("系统消息")
        self.ui_systemInfo_groupBox.setStyleSheet("""
            QGroupBox {
                border: 1px solid #D7E0EC;
                border-radius: 10px;
                margin-top: 10px;
                font-size: 15px;
                font-weight: bold;
                color: #1269D3;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 5px;
            }
        """)

        self.ui_systemInfo_textEdit = QTextEdit()
        self.ui_systemInfo_textEdit.setReadOnly(True)
        self.ui_systemInfo_textEdit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.ui_systemInfo_textEdit.setStyleSheet("""
            QTextEdit {
                background-color: #101820;
                color: #D7E7FF;
                border: 1px solid #26384A;
                border-radius: 8px;
                font-size: 14px;
                padding: 8px;
            }
        """)

        vLayout2 = QVBoxLayout()
        vLayout2.addWidget(self.ui_systemInfo_textEdit)
        self.ui_systemInfo_groupBox.setLayout(vLayout2)

        # =========================
        # 缩略图
        # =========================
        self.ui_lastPicture_groupBox = QGroupBox("缩略图")
        self.ui_lastPicture_groupBox.setFixedSize(280, 220)
        self.ui_lastPicture_groupBox.setStyleSheet("""
            QGroupBox {
                border: 1px solid #D7E0EC;
                border-radius: 10px;
                margin-top: 10px;
                font-size: 15px;
                font-weight: bold;
                color: #1269D3;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 5px;
            }
        """)
        self.ui_lastpicture_label = QLabel("空")
        self.ui_lastpicture_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ui_lastpicture_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.ui_lastpicture_label.setStyleSheet("""
            QLabel {
                background-color: #F8FAFD;
                color: #8A98AA;
                border: 1px dashed #B7C5D8;
                border-radius: 8px;
                font-size: 15px;
                font-weight: bold;
            }
        """)

        vLayout3 = QVBoxLayout()
        vLayout3.addWidget(self.ui_lastpicture_label)
        self.ui_lastPicture_groupBox.setLayout(vLayout3)

        hLayout3 = QHBoxLayout()
        hLayout3.setSpacing(15)
        hLayout3.addWidget(self.ui_systemInfo_groupBox)
        hLayout3.addWidget(self.ui_lastPicture_groupBox)

        # 界面整体布局
        vLayout4 = QVBoxLayout()
        vLayout4.addWidget(self.ui_top_frame)
        vLayout4.addLayout(hLayout2)
        vLayout4.addLayout(hLayout3)

        centralWidget = QWidget()
        centralWidget.setLayout(vLayout4)
        self.setCentralWidget(centralWidget)

    def func_updateTime(self):
        current_time = QDateTime.currentDateTime()
        time_text = current_time.toString("yyyy-MM-dd hh:mm:ss")
        self.ui_currentTime_label.setText(time_text)

    def func_addSystemLog(self, text):
        # 时间格式转换
        current_time = QDateTime.currentDateTime().toString("HH:mm:ss")
        tempText = f"[{current_time}] {text}"
        # 输出时间
        self.ui_systemInfo_textEdit.append(tempText)

    def func_updateImage1(self, frame):
        if frame is None:
            return

        display_frame = frame.copy()

        rgb_frame = cv2.cvtColor(display_frame, cv2.COLOR_BGR2RGB)

        height, width, channel = rgb_frame.shape
        bytes_per_line = channel * width

        qimage = QImage(
            rgb_frame.data,
            width,
            height,
            bytes_per_line,
            QImage.Format.Format_RGB888
        ).copy()

        pixmap = QPixmap.fromImage(qimage)

        self.ui_camera1_label.setPixmap(
            pixmap.scaled(
                self.ui_camera1_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
        )

    def func_updateImage2(self, frame):
        if frame is None:
            return

        display_frame = frame.copy()

        rgb_frame = cv2.cvtColor(display_frame, cv2.COLOR_BGR2RGB)

        height, width, channel = rgb_frame.shape
        bytes_per_line = channel * width

        qimage = QImage(
            rgb_frame.data,
            width,
            height,
            bytes_per_line,
            QImage.Format.Format_RGB888
        ).copy()

        pixmap = QPixmap.fromImage(qimage)

        self.ui_camera2_label.setPixmap(
            pixmap.scaled(
                self.ui_camera2_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
        )

    def func_handleButtonPressed(self, key_id):
        # 1、按键1按下，改变模式
        if key_id == 1:
            self.func_changeCamera2Mode()
        # 2、按键2按下，播放/停止
        elif key_id == 2:
            self.func_playVideo()
        # 3、按键3按下，切换视频
        elif key_id == 3:
            self.func_switchVideo()
        # 4、按键4按下，导出视频
        elif key_id == 4:
            self.func_exportCurrentVideo()
        # 5、按键5按下，删除视频
        elif key_id == 5:
            self.func_deleteCurrentVideo()

    def func_changeCamera2Mode(self):
        # 1、如果当前状态是实时画面模式，那么切换到回放模式
        if self.camera2_mode == "label":
            # 1.1 暂停摄像头2线程
            self.camera2_thread.func_pauseThread()

            # 1.2 改变标志位并切换画面为回放状态
            self.camera2_mode = "video"
            self.ui_camera2_stackWidget.setCurrentWidget(self.ui_camera2_videoWidget)

            # 1.3 刷新一下本地存在的mp4文件，然后进行加载
            self.func_addSystemLog("已切换到视频回放模式！")

            video_dir = "/home/elf/SmartCamera/video"
            self.video_list = [
                os.path.join(video_dir, file)
                for file in os.listdir(video_dir)
                if file.startswith("video_") and file.lower().endswith(".mp4")
            ]
            # 按文件名排序，因为 video_20260526_153012.mp4 这种命名本身就是时间顺序
            self.video_list.sort()

            self.func_loadCamera2Video(len(self.video_list) - 1)     # 默认选择最近拍摄的视频

        # 2、如果当前状态是回放模式，那么切换到展示图片模式
        elif self.camera2_mode == "video":
            # 1、停止播放当前的视频
            self.ui_camera2_mediaPlayer.pause()

            # 2、改变当前的模式
            self.camera2_mode = "picture"
            self.func_addSystemLog("已切换到展示图片模式！")

            picture_dir = "/home/elf/SmartCamera/screenshot"
            os.makedirs(picture_dir, exist_ok=True)

            self.picture_list = [
                os.path.join(picture_dir, file)
                for file in os.listdir(picture_dir)
                if file.lower().endswith((".jpg", ".png", ".jpeg"))
            ]

            self.picture_list.sort()

            # 4、默认显示最新图片
            if self.picture_list:
                self.current_picture_index = len(self.picture_list) - 1
                self.current_picture_path = self.picture_list[self.current_picture_index]

                self.func_showPicture(self.current_picture_path)

                self.func_addSystemLog(f"当前图片：{os.path.basename(self.current_picture_path)}")
            else:
                self.current_picture_index = -1
                self.current_picture_path = None
                self.ui_lastpicture_label.setText("暂无图片")
                self.func_addSystemLog("没有可以展示的截图！")

        # 3、如果当前状态是展示图片模式，那么切换到实时画面模式
        elif self.camera2_mode == "picture":
            # 1. 停止播放并清空视频源
            self.ui_camera2_mediaPlayer.stop()
            self.ui_camera2_mediaPlayer.setSource(QUrl())

            # 2. 恢复摄像头线程
            self.camera2_thread.func_resumeThread()

            # 3. 切换模式标志和界面
            self.camera2_mode = "label"
            self.ui_camera2_stackWidget.setCurrentWidget(self.ui_camera2_label)

            self.func_addSystemLog("已切换到实时画面模式！")

    def func_loadCamera2Video(self, index):
        if not self.video_list:
            self.current_video_index = -1
            self.current_video_path = None
            self.camera2_wait_first_frame = False

            self.ui_camera2_mediaPlayer.stop()
            self.ui_camera2_mediaPlayer.setSource(QUrl())

            self.func_addSystemLog("暂无本地视频文件！")
            return

        # 防止越界，做循环切换
        if index < 0:
            index = len(self.video_list) - 1
        elif index >= len(self.video_list):
            index = 0

        self.current_video_index = index
        self.current_video_path = self.video_list[self.current_video_index]

        self.ui_camera2_mediaPlayer.stop()

        # 等待第一帧到来后自动暂停
        self.camera2_wait_first_frame = True

        self.ui_camera2_mediaPlayer.setSource(
            QUrl.fromLocalFile(self.current_video_path)
        )

        self.ui_camera2_mediaPlayer.setPosition(0)
        self.ui_camera2_mediaPlayer.play()

        self.func_addSystemLog(
            f"当前视频：{os.path.basename(self.current_video_path)}"
        )

    def func_camera2_firstFrameArrived(self, frame):
        if not self.camera2_wait_first_frame:
            return

        if not frame.isValid():
            return

        self.camera2_wait_first_frame = False

        self.ui_camera2_mediaPlayer.pause()       # 第一帧已经真正渲染到 QVideoWidget 了，这时暂停

    def func_playVideo(self):
        if self.camera2_mode == "picture":
            self.func_addSystemLog("当前为图片展示模式，无法播放视频！")
            return

        if self.camera2_mode != "video":
            self.func_addSystemLog("请先切换到视频回放模式！")
            return

        if self.current_video_path is None:
            self.func_addSystemLog("没有可播放的视频！")
            return

        if self.ui_camera2_mediaPlayer.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.ui_camera2_mediaPlayer.pause()
            self.func_addSystemLog("视频已暂停！")
        else:
            self.ui_camera2_mediaPlayer.play()
            self.func_addSystemLog("视频开始播放！")

    def func_switchVideo(self):
        if self.camera2_mode == "label":
            self.func_addSystemLog("请先切换到回放模式或者图片展示模式！")
            return

        elif self.camera2_mode == "video":
            if not self.video_list:
                self.func_addSystemLog("没有可切换的视频！")
                return

            # 如果当前还没有选中视频，默认从最新的视频开始
            if self.current_video_index < 0:
                next_index = len(self.video_list) - 1
            # 如果当前已经是最旧的视频，再切换就回到最新的视频
            elif self.current_video_index == 0:
                next_index = len(self.video_list) - 1
            # 否则一直往更旧的视频切换
            else:
                next_index = self.current_video_index - 1

            self.func_loadCamera2Video(next_index)

        elif self.camera2_mode == "picture":
            if not self.picture_list:
                self.func_addSystemLog("没有可切换的图片！")
                return

            if self.current_picture_index < 0:
                next_index = len(self.picture_list) - 1
            elif self.current_picture_index == 0:
                next_index = len(self.picture_list) - 1
            else:
                next_index = self.current_picture_index - 1

            self.current_picture_index = next_index
            self.current_picture_path = self.picture_list[self.current_picture_index]

            self.func_showPicture(self.current_picture_path)

            self.func_addSystemLog(f"当前图片：{os.path.basename(self.current_picture_path)}")

    def func_exportCurrentVideo(self):
        # 1、正在上传时，防止重复上传
        if self.export_thread is not None and self.export_thread.isRunning():
            self.func_addSystemLog("当前正在上传文件，请稍后！")
            return

        # 2、正在删除时，也不允许上传
        if self.delete_thread is not None and self.delete_thread.isRunning():
            self.func_addSystemLog("当前正在删除文件，请稍后！")
            return

        # 3、实时画面模式下，如果刚刚有手势截图，则允许手动上传最近截图
        if self.camera2_mode == "label":
            if self.current_picture_path is None:
                self.func_addSystemLog("当前没有可上传的手势截图或视频！")
                return

            current_file = self.current_picture_path
            file_type = "picture"

        # 4、视频模式，上传当前视频
        elif self.camera2_mode == "video":
            if self.current_video_path is None:
                self.func_addSystemLog("当前没有可上传的视频！")
                return

            current_file = self.current_video_path
            file_type = "video"

        # 5、图片模式，上传当前手势截图
        elif self.camera2_mode == "picture":
            if self.current_picture_path is None:
                self.func_addSystemLog("当前没有可上传的图片！")
                return

            current_file = self.current_picture_path
            file_type = "picture"

        else:
            self.func_addSystemLog("当前模式异常，无法上传！")
            return

        # 6、启动云端上传线程
        self.export_thread = ExportThread(current_file, file_type)
        self.export_thread.signal_message.connect(self.func_addSystemLog)
        self.export_thread.signal_finished.connect(self.func_exportFinished)
        self.export_thread.start()

        self.func_addSystemLog(
            f"开始上传文件：{os.path.basename(current_file)}"
        )

    def func_exportFinished(self, success, file_path, file_type, export_type):
        if not success:
            self.func_addSystemLog("文件上传失败，本地文件已保留！")
            return

        self.func_addSystemLog(
            f"文件已成功上传到云端：{os.path.basename(file_path)}"
        )

    def func_deleteCurrentVideo(self):
        # 1、正在导出时，不允许删除
        if self.export_thread is not None and self.export_thread.isRunning():
            self.func_addSystemLog("当前文件正在导出，暂时不能删除！")
            return

        # 2、正在删除时，防止重复删除
        if self.delete_thread is not None and self.delete_thread.isRunning():
            self.func_addSystemLog("当前正在删除文件，请稍后！")
            return

        # 3、实时画面模式下没有文件可以删除
        if self.camera2_mode == "label":
            self.func_addSystemLog("当前为实时画面模式，没有可删除的文件！")
            return

        # 4、视频模式，删除当前视频
        if self.camera2_mode == "video":
            if self.current_video_path is None:
                self.func_addSystemLog("当前没有可删除的视频！")
                return

            current_file = self.current_video_path
            file_type = "video"

            # 删除视频前，先停止播放器并释放文件
            self.ui_camera2_mediaPlayer.stop()
            self.ui_camera2_mediaPlayer.setSource(QUrl())

        # 5、图片模式，删除当前图片
        elif self.camera2_mode == "picture":
            if self.current_picture_path is None:
                self.func_addSystemLog("当前没有可删除的图片！")
                return

            current_file = self.current_picture_path
            file_type = "picture"

        else:
            self.func_addSystemLog("当前模式异常，无法删除！")
            return

        # 6、启动删除线程
        self.delete_thread = DeleteThread(current_file, file_type)
        self.delete_thread.signal_message.connect(self.func_addSystemLog)
        self.delete_thread.signal_finished.connect(self.func_deleteFinished)
        self.delete_thread.start()

        self.func_addSystemLog(
            f"开始删除文件：{os.path.basename(current_file)}"
        )

    def func_deleteFinished(self, success, file_path, file_type):
        if not success:
            self.func_addSystemLog("文件删除失败！")
            return

        # 删除成功后，主界面负责更新列表并显示下一个
        if file_type == "video":
            self.func_removeVideoAfterDelete(file_path)

        elif file_type == "picture":
            self.func_removePictureAfterDelete(file_path)

    def func_removeVideoAfterDelete(self, file_path):
        # 1、记录被删除视频原来的索引
        if file_path in self.video_list:
            delete_index = self.video_list.index(file_path)
            self.video_list.remove(file_path)
        else:
            delete_index = self.current_video_index

        # 2、如果删除后没有视频
        if not self.video_list:
            self.current_video_index = -1
            self.current_video_path = None

            self.ui_camera2_mediaPlayer.stop()
            self.ui_camera2_mediaPlayer.setSource(QUrl())

            self.func_addSystemLog("当前没有剩余视频！")
            return

        # 3、删除后显示比当前视频更旧的那个
        next_index = delete_index - 1

        # 4、如果删除的是最旧的视频，就回到最新的视频
        if next_index < 0:
            next_index = len(self.video_list) - 1

        # 5、加载下一个要显示的视频
        self.func_loadCamera2Video(next_index)

    def func_removePictureAfterDelete(self, file_path):
        # 1、记录被删除图片原来的索引
        if file_path in self.picture_list:
            delete_index = self.picture_list.index(file_path)
            self.picture_list.remove(file_path)
        else:
            delete_index = self.current_picture_index

        # 2、如果删除后没有图片
        if not self.picture_list:
            self.current_picture_index = -1
            self.current_picture_path = None

            self.ui_lastpicture_label.clear()
            self.ui_lastpicture_label.setText("暂无图片")

            self.func_addSystemLog("当前没有剩余图片！")
            return

        # 3、删除后显示更旧的图片
        next_index = delete_index - 1

        # 4、如果删除的是最旧图片，就回到最新图片
        if next_index < 0:
            next_index = len(self.picture_list) - 1

        self.current_picture_index = next_index
        self.current_picture_path = self.picture_list[self.current_picture_index]

        self.func_showPicture(self.current_picture_path)

        self.func_addSystemLog(
            f"当前图片：{os.path.basename(self.current_picture_path)}"
        )

    def func_handleCamera2Picture(self, picture_path):
        # 手势截图只保存到本地和显示缩略图，不自动上传
        if picture_path is None or not os.path.exists(picture_path):
            self.func_addSystemLog("手势截图路径无效！")
            return

        self.func_showPicture(picture_path)

        if picture_path not in self.picture_list:
            self.picture_list.append(picture_path)
            self.picture_list.sort()

        self.current_picture_path = picture_path
        self.current_picture_index = self.picture_list.index(picture_path)

        self.func_addSystemLog(
            f"已保存手势截图：{os.path.basename(picture_path)}，如需上传请按导出键。"
        )

    def func_handleViolationPicture(self, frame, file_name):
        # 违规图像：本地只覆盖保存一张最新图，同时直接上传云端
        if frame is None:
            self.func_addSystemLog("违规图像无效，无法上传！")
            return

        self.func_saveLatestAlarmPicture(frame)
        self.func_showPicture(self.latest_alarm_path)

        self.func_addSystemLog(
            f"收到违规图像，已更新最新缩略图，准备自动上传：{file_name}"
        )

        upload_thread = CloudFrameUploadThread(frame, file_name, "violation")
        upload_thread.signal_message.connect(self.func_addSystemLog)
        upload_thread.signal_finished.connect(self.func_violationUploadFinished)

        self.cloud_upload_thread_list.append(upload_thread)

        upload_thread.finished.connect(
            lambda t=upload_thread: self.cloud_upload_thread_list.remove(t)
            if t in self.cloud_upload_thread_list else None
        )

        upload_thread.start()

    def func_handleDangerPicture(self, frame, file_name):
        # 危险图像：本地只覆盖保存一张最新图，同时直接上传云端
        if frame is None:
            self.func_addSystemLog("危险图像无效，无法上传！")
            return

        self.func_saveLatestAlarmPicture(frame)
        self.func_showPicture(self.latest_alarm_path)

        self.func_addSystemLog(
            f"收到危险图像，已更新最新缩略图，准备自动上传：{file_name}"
        )

        upload_thread = CloudFrameUploadThread(frame, file_name, "danger")
        upload_thread.signal_message.connect(self.func_addSystemLog)
        upload_thread.signal_finished.connect(self.func_dangerUploadFinished)

        self.cloud_upload_thread_list.append(upload_thread)

        upload_thread.finished.connect(
            lambda t=upload_thread: self.cloud_upload_thread_list.remove(t)
            if t in self.cloud_upload_thread_list else None
        )

        upload_thread.start()

    def func_dangerUploadFinished(self, success, file_name, file_type):
        if success:
            self.func_addSystemLog(
                f"危险图像自动上传完成：{file_name}"
            )
        else:
            self.func_addSystemLog(
                f"危险图像自动上传失败，未保存本地文件：{file_name}"
            )

    def func_violationUploadFinished(self, success, file_name, file_type):
        if success:
            self.func_addSystemLog(
                f"违规图像自动上传完成：{file_name}"
            )
        else:
            self.func_addSystemLog(
                f"违规图像自动上传失败，未保存本地文件：{file_name}"
            )

    def func_playWarningVoice(self, voice_key):
        # 这里只接收语音文件编号，例如 fire / smoke / no_mask。
        # 如果是多个语音，用 + 连接，例如 no_mask+no_gloves。
        if voice_key is None or str(voice_key).strip() == "":
            return

        voice_key_text = str(voice_key).strip()
        voice_key_text = voice_key_text.replace("，", "+").replace(",", "+").replace("、", "+")
        voice_key_list = [
            key.strip()
            for key in voice_key_text.split("+")
            if key.strip() != ""
        ]

        if len(voice_key_list) == 0:
            return

        # 和图片上传保持同一个间隔，防止持续触发时反复播报。
        # 多个违规时，分别对每个语音编号做冷却判断。
        now = time.time()
        need_play_key_list = []

        for key in voice_key_list:
            last_voice_time = self.last_voice_time_dict.get(key, 0)
            if now - last_voice_time >= self.voice_interval:
                need_play_key_list.append(key)

        if len(need_play_key_list) == 0:
            return

        # 如果当前还有语音正在播放，直接跳过，避免排队一直响
        for thread in self.speech_thread_list:
            if thread.isRunning():
                return

        for key in need_play_key_list:
            self.last_voice_time_dict[key] = now

        play_voice_key = "+".join(need_play_key_list)
        speech_thread = SpeechThread(play_voice_key)
        speech_thread.signal_message.connect(self.func_addSystemLog)

        self.speech_thread_list.append(speech_thread)

        speech_thread.finished.connect(
            lambda t=speech_thread: self.speech_thread_list.remove(t)
            if t in self.speech_thread_list else None
        )

        speech_thread.start()

    def func_saveLatestAlarmPicture(self, frame):
        if frame is None:
            return False

        try:
            os.makedirs(self.latest_alarm_dir, exist_ok=True)
            save_ok = cv2.imwrite(self.latest_alarm_path, frame)
            if not save_ok:
                self.func_addSystemLog("最新缩略图保存失败！")
                return False
            return True
        except Exception as e:
            self.func_addSystemLog(f"最新缩略图保存异常：{e}")
            return False

    def func_showFrameInThumbnail(self, frame):
        if frame is None:
            return

        display_frame = frame.copy()
        rgb_frame = cv2.cvtColor(display_frame, cv2.COLOR_BGR2RGB)

        height, width, channel = rgb_frame.shape
        bytes_per_line = channel * width

        qimage = QImage(
            rgb_frame.data,
            width,
            height,
            bytes_per_line,
            QImage.Format.Format_RGB888
        ).copy()

        pixmap = QPixmap.fromImage(qimage)

        self.ui_lastpicture_label.setPixmap(
            pixmap.scaled(
                self.ui_lastpicture_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
        )

    def func_showPicture(self, picture_path):
        pixmap = QPixmap(picture_path)

        if pixmap.isNull():
            self.func_addSystemLog("图片加载失败!")
            return

        pixmap = pixmap.scaled(
            self.ui_lastpicture_label.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        )

        self.ui_lastpicture_label.setPixmap(pixmap)

    def func_showLatestPicture(self):
        picture_dir = "/home/elf/SmartCamera/screenshot"
        os.makedirs(picture_dir, exist_ok=True)

        picture_list = glob.glob(os.path.join(picture_dir, "*.jpg"))
        picture_list += glob.glob(os.path.join(picture_dir, "*.png"))
        picture_list += glob.glob(os.path.join(picture_dir, "*.jpeg"))

        if len(picture_list) == 0:
            self.func_addSystemLog("暂无本地截图可以展示!")
            return

        latest_picture = max(picture_list, key=os.path.getmtime)
        self.func_showPicture(latest_picture)