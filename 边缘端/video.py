import pyttsx3

engine = pyttsx3.init()  # 初始化引擎
engine.save_to_file("警告，未佩戴口罩！","./voice/no_mask.wav")  # 保存为音频文件
engine.save_to_file("警告，未佩戴头套！","./voice/no_head_mask.wav")  # 保存为音频文件
engine.save_to_file("警告，未佩戴手套！","./voice/no_gloves.wav")  # 保存为音频文件
engine.save_to_file("警告，未穿实验服！","./voice/no_labcoat.wav")  # 保存为音频文件
engine.save_to_file("警告，未佩戴护目镜！","./voice/no_goggles.wav")  # 保存为音频文件

engine.save_to_file("警告，实验室禁止进食！","./voice/eating.wav")  # 保存为音频文件
engine.save_to_file("警告，实验室禁止饮水！","./voice/drinking.wav")  # 保存为音频文件

engine.save_to_file("危险，检测到明火！","./voice/fire.wav")  # 保存为音频文件
engine.save_to_file("危险，检测到烟雾！！","./voice/smoke.wav")  # 保存为音频文件

engine.runAndWait()  # 等待语音生成完成