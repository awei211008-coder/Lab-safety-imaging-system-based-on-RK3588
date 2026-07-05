import os
import subprocess
import cv2
import requests

from PySide6.QtCore import QThread, Signal


# PC端网页服务器地址，后续只需要改这里即可
SERVER_URL = "http://192.168.3.22:8000"
UPLOAD_TOKEN = "smartcamera123"


def upload_file_to_cloud(file_path, file_type, signal_message=None):
    """
    将本地文件上传到 PC 端 / 云端网页服务器。
    file_type 可以是 video / picture / violation / danger 等，用于服务器端区分文件类型。
    """
    upload_url = f"{SERVER_URL}/upload"

    if file_path is None or not os.path.exists(file_path):
        if signal_message is not None:
            signal_message.emit("当前文件不存在，无法上传到云端！")
        return False

    file_name = os.path.basename(file_path)

    try:
        if signal_message is not None:
            signal_message.emit(f"开始上传文件到云端：{file_name}")

        with open(file_path, "rb") as f:
            files = {
                "file": (file_name, f, "application/octet-stream")
            }

            data = {
                "token": UPLOAD_TOKEN,
                "file_type": file_type
            }

            response = requests.post(
                upload_url,
                files=files,
                data=data,
                timeout=(5, 600)
            )

        if response.status_code == 200:
            result = response.json()

            if result.get("success"):
                if signal_message is not None:
                    signal_message.emit(f"文件已上传到云端：{file_name}")
                return True
            else:
                if signal_message is not None:
                    signal_message.emit(f"云端接收失败：{result.get('message')}")
                return False

        else:
            if signal_message is not None:
                signal_message.emit(f"上传失败，状态码：{response.status_code}")
            return False

    except Exception as e:
        if signal_message is not None:
            signal_message.emit(f"上传到云端失败：{e}")
        return False


def upload_image_bytes_to_cloud(image_bytes, file_name, file_type, signal_message=None):
    """
    直接把内存中的 JPG 图片上传到云端，不在本地生成违规/危险图片文件。
    """
    upload_url = f"{SERVER_URL}/upload"

    if image_bytes is None or len(image_bytes) == 0:
        if signal_message is not None:
            signal_message.emit("图像数据为空，无法上传到云端！")
        return False

    try:
        if signal_message is not None:
            signal_message.emit(f"开始上传图像到云端：{file_name}")

        files = {
            "file": (file_name, image_bytes, "image/jpeg")
        }

        data = {
            "token": UPLOAD_TOKEN,
            "file_type": file_type
        }

        response = requests.post(
            upload_url,
            files=files,
            data=data,
            timeout=(5, 60)
        )

        if response.status_code == 200:
            result = response.json()

            if result.get("success"):
                if signal_message is not None:
                    signal_message.emit(f"图像已上传到云端：{file_name}")
                return True
            else:
                if signal_message is not None:
                    signal_message.emit(f"云端接收失败：{result.get('message')}")
                return False

        else:
            if signal_message is not None:
                signal_message.emit(f"上传失败，状态码：{response.status_code}")
            return False

    except Exception as e:
        if signal_message is not None:
            signal_message.emit(f"上传到云端失败：{e}")
        return False


class ExportThread(QThread):
    signal_message = Signal(str)
    signal_finished = Signal(bool, str, str, str)
    # 参数含义：
    # bool：是否上传成功
    # str：文件路径
    # str：文件类型 video / picture / violation / danger
    # str：上传方式 cloud / none

    def __init__(self, file_path, file_type):
        super().__init__()
        self.file_path = file_path
        self.file_type = file_type

    def run(self):
        upload_ok = upload_file_to_cloud(
            self.file_path,
            self.file_type,
            self.signal_message
        )

        if upload_ok:
            self.signal_finished.emit(True, self.file_path, self.file_type, "cloud")
        else:
            self.signal_finished.emit(False, self.file_path, self.file_type, "cloud")


class CloudUploadThread(QThread):
    signal_message = Signal(str)
    signal_finished = Signal(bool, str, str)
    # 参数含义：
    # bool：是否上传成功
    # str：文件路径
    # str：文件类型 video / picture / violation / danger
    #
    # 这个线程保留给本地文件自动上传使用。

    def __init__(self, file_path, file_type):
        super().__init__()
        self.file_path = file_path
        self.file_type = file_type

    def run(self):
        upload_ok = upload_file_to_cloud(
            self.file_path,
            self.file_type,
            self.signal_message
        )

        self.signal_finished.emit(upload_ok, self.file_path, self.file_type)


class CloudFrameUploadThread(QThread):
    signal_message = Signal(str)
    signal_finished = Signal(bool, str, str)
    # 参数含义：
    # bool：是否上传成功
    # str：文件名
    # str：文件类型 violation / danger

    def __init__(self, frame, file_name, file_type):
        super().__init__()
        self.frame = frame.copy()
        self.file_name = file_name
        self.file_type = file_type

    def run(self):
        try:
            encode_ok, jpg_data = cv2.imencode(
                ".jpg",
                self.frame,
                [cv2.IMWRITE_JPEG_QUALITY, 90]
            )

            if not encode_ok:
                self.signal_message.emit("图像编码失败，无法上传到云端！")
                self.signal_finished.emit(False, self.file_name, self.file_type)
                return

            upload_ok = upload_image_bytes_to_cloud(
                jpg_data.tobytes(),
                self.file_name,
                self.file_type,
                self.signal_message
            )

            self.signal_finished.emit(upload_ok, self.file_name, self.file_type)

        except Exception as e:
            self.signal_message.emit(f"图像上传线程异常：{e}")
            self.signal_finished.emit(False, self.file_name, self.file_type)


class SpeechThread(QThread):
    signal_message = Signal(str)

    def __init__(self, voice_key):
        super().__init__()
        self.voice_key = voice_key

    def run(self):
        if self.voice_key is None or str(self.voice_key).strip() == "":
            return

        voice_key_text = str(self.voice_key).strip()

        # 支持一个事件播放多个语音文件。
        # 例如 no_mask+no_gloves 会依次播放 no_mask.wav 和 no_gloves.wav。
        voice_key_text = voice_key_text.replace("，", "+").replace(",", "+").replace("、", "+")
        voice_key_list = [
            key.strip()
            for key in voice_key_text.split("+")
            if key.strip() != ""
        ]

        if len(voice_key_list) == 0:
            return

        for voice_key in voice_key_list:
            self.func_playOneVoice(voice_key)

    def func_playOneVoice(self, voice_key):
        # 只播放固定音频文件，不再调用 espeak/espeak-ng 读取中文。
        # 避免出现 "Chinese letter" 这类错误播报。
        voice_dir = "/home/elf/SmartCamera/voice"
        candidate_files = [
            os.path.join(voice_dir, f"{voice_key}.wav"),
            os.path.join(voice_dir, f"{voice_key}.mp3"),
        ]

        audio_path = None
        for file_path in candidate_files:
            if os.path.exists(file_path):
                audio_path = file_path
                break

        if audio_path is None:
            self.signal_message.emit(
                f"未找到语音文件：{voice_key}.wav，请放到 /home/elf/SmartCamera/voice/"
            )
            return False

        if audio_path.lower().endswith(".wav"):
            command_list = [
                ["aplay", "-q", audio_path],
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", audio_path],
            ]
        else:
            command_list = [
                ["mpg123", "-q", audio_path],
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", audio_path],
            ]

        for cmd in command_list:
            try:
                result = subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10
                )

                if result.returncode == 0:
                    return True

            except FileNotFoundError:
                continue
            except Exception as e:
                self.signal_message.emit(f"语音文件播放失败：{e}")
                return False

        self.signal_message.emit("未找到可用播放器，wav请安装/使用 aplay，mp3请安装 mpg123 或 ffmpeg。")
        return False

class DeleteThread(QThread):
    signal_message = Signal(str)
    signal_finished = Signal(bool, str, str)
    # 参数含义：
    # bool：是否删除成功
    # str：文件路径
    # str：文件类型 video / picture / violation / danger

    def __init__(self, file_path, file_type):
        super().__init__()
        self.file_path = file_path
        self.file_type = file_type

    def run(self):
        if self.file_path is None or not os.path.exists(self.file_path):
            self.signal_message.emit("当前文件不存在，无法删除！")
            self.signal_finished.emit(False, self.file_path, self.file_type)
            return

        try:
            os.remove(self.file_path)

            self.signal_message.emit(
                f"文件已删除：{os.path.basename(self.file_path)}"
            )

            self.signal_finished.emit(True, self.file_path, self.file_type)

        except Exception as e:
            self.signal_message.emit(f"文件删除失败：{e}")
            self.signal_finished.emit(False, self.file_path, self.file_type)
