#!/bin/bash

# GPIO3_B5 -- 109   GPIO3_B4 -- 108   GPIO3_A2 -- 98   GPIO3_B0 -- 104   GPIO3_A1 -- 97  GPIO3_A5 -- 101  GPIO3_B1 -- 105
# 配置GPIO3_B5为输入模式，控制摄像头2模式的切换
# 配置GPIO3_B4为输入模式，控制回放模式视频的播放/停止
# 配置GPIO3_A2为输入模式，控制回放模式视频的上下切换
# 配置GPIO3_B0为输入模式，控制回放模式视频的导出
# 配置GPIO3_A1为输入模式，控制回放模式视频的删除
# 配置GPIO3_A5为输入模式，用于接收烟雾传感器的高低电平
# 配置GPIO3_B1为输入模式，用于接收火焰传感器的高低电平
IN_GPIOS="108 109 98 104 97 101 105"

for GPIO in $IN_GPIOS
do
    if [ ! -d /sys/class/gpio/gpio$GPIO ]; then
        echo $GPIO > /sys/class/gpio/export
        sleep 0.1
    fi

    echo in > /sys/class/gpio/gpio$GPIO/direction

    chmod 666 /sys/class/gpio/gpio$GPIO/direction
    chmod 666 /sys/class/gpio/gpio$GPIO/value
done


# GPIO3_B3 -- 107
# 配置GPIO3_B3为输出模式，控制灯光的打开/关闭
OUT_GPIOS="107"

for GPIO in $OUT_GPIOS
do
    if [ ! -d /sys/class/gpio/gpio$GPIO ]; then
        echo $GPIO > /sys/class/gpio/export
        sleep 0.1
    fi

    # 设置为输出模式，默认先关闭灯
    echo out > /sys/class/gpio/gpio$GPIO/direction
    echo 0 > /sys/class/gpio/gpio$GPIO/value

    chmod 666 /sys/class/gpio/gpio$GPIO/direction
    chmod 666 /sys/class/gpio/gpio$GPIO/value
done