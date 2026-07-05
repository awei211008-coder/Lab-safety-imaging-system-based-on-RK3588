import time
from PySide6.QtCore import QThread, Signal


class ButtonThread(QThread):
    signal_buttonPressed = Signal(int)
    signal_message = Signal(str)

    def __init__(self):
        super().__init__()

        self.is_running = True

        # 按键编号 : GPIO编号
        self.key_gpio_map = {
            1: 109,   # GPIO3_B5
            2: 108,   # GPIO3_B4
            3: 98,    # GPIO3_A2
            4: 104,   # GPIO3_B0
            5: 97,    # GPIO3_A1
        }

        # 低电平表示按下
        self.active_low = True

        # 记录上一次状态，避免启动时误触发
        self.last_key_state = self.read_all_buttons()

    def run(self):
        while self.is_running:
            key_states = self.read_all_buttons()

            for key_id, key_value in key_states.items():
                last_value = self.last_key_state.get(key_id, 0)

                # 从没按下 0 变成按下 1，才发送信号
                if last_value == 0 and key_value == 1:
                    self.signal_buttonPressed.emit(key_id)

                self.last_key_state[key_id] = key_value

            time.sleep(0.05)

    def read_all_buttons(self):
        key_states = {}

        for key_id, gpio_number in self.key_gpio_map.items():
            gpio_value = self.read_gpio_value(gpio_number)

            if self.active_low:
                key_pressed = 1 if gpio_value == 0 else 0
            else:
                key_pressed = 1 if gpio_value == 1 else 0

            key_states[key_id] = key_pressed

        return key_states

    def read_gpio_value(self, gpio_number):
        gpio_value_path = f"/sys/class/gpio/gpio{gpio_number}/value"

        try:
            with open(gpio_value_path, "r") as file:
                return int(file.read().strip())
        except Exception as e:
            self.signal_message.emit(f"读取 GPIO{gpio_number} 失败: {e}")
            # 读取失败时默认没按下
            return 1 if self.active_low else 0

    def stop(self):
        self.is_running = False