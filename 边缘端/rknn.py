import cv2
from rknnlite.api import RKNNLite
import numpy as np


#指定加载RKNN模型的位置
RKNN_MODEL = "./best.rknn"

#模型检测的类别，类别一共 12 种
CLASSES = ['Drinking','Eating','Gloves','Googles','Head Mask','Lab Coat','Mask','No Gloves','No Head Mask','No Lab coat','No Mask','No googles']

OBJ_THRESH = 0.25  #过滤掉低置信度的检测框（减少误检）
NMS_THRESH = 0.75  #合并高度重叠的检测框（避免重复检测）------值越小，NMS越严格（保留的框越少）；值越大，NMS越宽松（保留的框越多）
MODEL_SIZE = (640, 640)  #模型的尺寸，宽*高==640*640

#为每个检测类别随机生成一种 BGR 颜色（用于可视化检测结果）
color_palette = np.random.uniform(0, 255, size=(len(CLASSES), 3))


#将输入图像按比例缩放到目标尺寸 new_shape，并在周围填充指定颜色（默认黑色），同时保持原始图像的宽高比不变。
def letter_box(im, new_shape, pad_color=(0, 0, 0), info_need=False):
    # Resize and pad image while meeting stride-multiple constraints
    shape = im.shape[:2]  # current shape [height, width]
    # 若为整数，转为正方形（如 640 → (640,640)）
    if isinstance(new_shape, int):
        new_shape = (new_shape, new_shape)   # 宽*高

    # Scale ratio  缩放比例，取最小比例，确保图像完全放入目标尺寸
    r = min(new_shape[0] / shape[0], new_shape[1] / shape[1])

    # Compute padding
    ratio = r  # width, height ratios
    new_unpad = int(round(shape[1] * r)), int(round(shape[0] * r))
    dw, dh = new_shape[1] - new_unpad[0], new_shape[0] - new_unpad[1]  # wh padding

    dw /= 2  # divide padding into 2 sides
    dh /= 2

    if shape[::-1] != new_unpad:  # resize
        im = cv2.resize(im, new_unpad, interpolation=cv2.INTER_LINEAR)
    top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
    left, right = int(round(dw - 0.1)), int(round(dw + 0.1))
    im = cv2.copyMakeBorder(im, top, bottom, left, right, cv2.BORDER_CONSTANT, value=pad_color)  # add border

    if info_need is True:
        return im, ratio, (dw, dh)
    else:
        return im    #返回缩放后的图像


#用于过滤低置信度检测框
def filter_boxes(boxes, box_confidences, box_class_probs):
    """Filter boxes with object threshold.
    """
    box_confidences = box_confidences.reshape(-1)
    candidate, class_num = box_class_probs.shape

    class_max_score = np.max(box_class_probs, axis=-1)
    classes = np.argmax(box_class_probs, axis=-1)

    _class_pos = np.where(class_max_score * box_confidences >= OBJ_THRESH)
    scores = (class_max_score * box_confidences)[_class_pos]

    boxes = boxes[_class_pos]
    classes = classes[_class_pos]

    return boxes, classes, scores


#去除高度重叠的冗余检测框，保留置信度最高的框
def nms_boxes(boxes, scores):
    """Suppress non-maximal boxes.
    # Returns
        keep: ndarray, index of effective boxes.
    """
    x = boxes[:, 0]
    y = boxes[:, 1]
    w = boxes[:, 2] - boxes[:, 0]
    h = boxes[:, 3] - boxes[:, 1]

    areas = w * h
    order = scores.argsort()[::-1]

    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(i)

        xx1 = np.maximum(x[i], x[order[1:]])
        yy1 = np.maximum(y[i], y[order[1:]])
        xx2 = np.minimum(x[i] + w[i], x[order[1:]] + w[order[1:]])
        yy2 = np.minimum(y[i] + h[i], y[order[1:]] + h[order[1:]])

        w1 = np.maximum(0.0, xx2 - xx1 + 0.00001)
        h1 = np.maximum(0.0, yy2 - yy1 + 0.00001)
        inter = w1 * h1

        ovr = inter / (areas[i] + areas[order[1:]] - inter)
        inds = np.where(ovr <= NMS_THRESH)[0]
        order = order[inds + 1]
    keep = np.array(keep)
    return keep


#DFL 的核心思想是将边界框坐标的预测建模为离散概率分布，而不是直接回归连续值。这种方法能更精确地定位物体，特别是对小物体效果显著。
def dfl(position):
    # Distribution Focal Loss (DFL)

    def softmax(x, axis=None):
        x = x - x.max(axis=axis, keepdims=True)
        y = np.exp(x)
        return y / y.sum(axis=axis, keepdims=True)

    n, c, h, w = position.shape
    p_num = 4
    mc = c // p_num
    y = position.reshape(n, p_num, mc, h, w)
    y = softmax(y, axis=2)
    acc_metrix = np.arange(mc, dtype=np.float32).reshape(1, 1, mc, 1, 1)
    y = (y * acc_metrix).sum(axis=2)

    return y


#用于将模型输出的边界框位置信息转换为实际坐标的关键函数
def box_process(position):
    grid_h, grid_w = position.shape[2:4]
    col, row = np.meshgrid(np.arange(0, grid_w), np.arange(0, grid_h))
    col = col.reshape(1, 1, grid_h, grid_w)
    row = row.reshape(1, 1, grid_h, grid_w)
    grid = np.concatenate((col, row), axis=1)
    stride = np.array([MODEL_SIZE[1] // grid_h, MODEL_SIZE[0] // grid_w]).reshape(1, 2, 1, 1)

    position = dfl(position)
    box_xy = grid + 0.5 - position[:, 0:2, :, :]
    box_xy2 = grid + 0.5 + position[:, 2:4, :, :]
    xyxy = np.concatenate((box_xy * stride, box_xy2 * stride), axis=1)

    return xyxy


#后处理部分，将模型原始输出转换为最终的检测结果（边界框、类别、置信度）
def post_process(input_data):
    boxes, scores, classes_conf = [], [], []
    defualt_branch = 3
    pair_per_branch = len(input_data) // defualt_branch
    # Python 忽略 score_sum 输出
    for i in range(defualt_branch):
        boxes.append(box_process(input_data[pair_per_branch * i]))
        classes_conf.append(input_data[pair_per_branch * i + 1])
        scores.append(np.ones_like(input_data[pair_per_branch * i + 1][:, :1, :, :], dtype=np.float32))

    def sp_flatten(_in):
        ch = _in.shape[1]
        _in = _in.transpose(0, 2, 3, 1)
        return _in.reshape(-1, ch)

    boxes = [sp_flatten(_v) for _v in boxes]
    classes_conf = [sp_flatten(_v) for _v in classes_conf]
    scores = [sp_flatten(_v) for _v in scores]

    boxes = np.concatenate(boxes)
    classes_conf = np.concatenate(classes_conf)
    scores = np.concatenate(scores)

    # filter according to threshold
    boxes, classes, scores = filter_boxes(boxes, scores, classes_conf)

    # nms
    nboxes, nclasses, nscores = [], [], []
    for c in set(classes):
        inds = np.where(classes == c)
        b = boxes[inds]
        c = classes[inds]
        s = scores[inds]
        keep = nms_boxes(b, s)

        if len(keep) != 0:
            nboxes.append(b[keep])
            nclasses.append(c[keep])
            nscores.append(s[keep])

    if not nclasses and not nscores:
        return None, None, None

    boxes = np.concatenate(nboxes)
    classes = np.concatenate(nclasses)
    scores = np.concatenate(nscores)

    return boxes, classes, scores


def draw_detections(image, boxes, scores, classes, ratio, pad):
    """
    在图像上绘制检测框和类别信息
    Args:
        image: 输入图像 (numpy数组)
        boxes: 检测框坐标列表 [[x1,y1,x2,y2], ...]
        scores: 置信度列表 [score1, score2, ...]
        classes: 类别ID列表 [class_id1, class_id2, ...]
    Returns:
        绘制后的图像
    """

    img_copy = image.copy()
    img_h, img_w = img_copy.shape[:2]

    dw, dh = pad

    for box, score, class_id in zip(boxes, scores, classes):
        x1, y1, x2, y2 = box

        # 从 letterbox 坐标还原到原图坐标
        left = int((x1 - dw) / ratio)
        top = int((y1 - dh) / ratio)
        right = int((x2 - dw) / ratio)
        bottom = int((y2 - dh) / ratio)

        # 限制坐标范围，防止越界
        left = max(0, min(left, img_w - 1))
        top = max(0, min(top, img_h - 1))
        right = max(0, min(right, img_w - 1))
        bottom = max(0, min(bottom, img_h - 1))

        # 获取类别颜色
        color = color_palette[int(class_id)]

        # 绘制边界框
        cv2.rectangle(img_copy, (left, top), (right, bottom), color, 2)

        # 准备标签文本
        label = f"{CLASSES[int(class_id)]}: {score:.2f}"

        # 计算文本尺寸
        (label_width, label_height), _ = cv2.getTextSize(
            label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)

        # 计算标签的位置
        label_x = left
        label_y = top - 5
        if label_y - label_height < 0:
            label_y = top + label_height + 5

        # 绘制标签背景
        cv2.rectangle(img_copy,
                      (label_x, label_y - label_height),
                      (label_x + label_width, label_y + label_height),
                      color, cv2.FILLED)

        # 绘制标签文本
        cv2.putText(img_copy, label, (label_x, label_y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    return img_copy


class YoloViaRknnModel:
    def __init__(self):
        # 创建RKNN对象
        self.rknn_lite = RKNNLite()

        # 加载RKNN模型
        print('---> Load RKNN model <---')
        ret = self.rknn_lite.load_rknn(RKNN_MODEL)
        if ret != 0:
            print('Load RKNN model failed')
            exit(ret)
        print('done')

        # 初始化 runtime 环境
        print('--> Init runtime environment <--')
        # run on RK356x/RK3588 with Debian OS, do not need specify target.
        ret = self.rknn_lite.init_runtime(core_mask=RKNNLite.NPU_CORE_0_1_2)                # 指定NPU设备
        if ret != 0:
            print('Init runtime environment failed!')
            exit(ret)
        print('done')

        self.boxes = None
        self.classes = None
        self.scores = None

        self.ratio = None
        self.pad = None

    def process(self, frame: np.array):
        # 预处理（保持模型输入640x640）
        img_input, self.ratio, self.pad = letter_box(
            im=frame,
            new_shape=(MODEL_SIZE[1], MODEL_SIZE[0]),
            pad_color=(0, 0, 0),
            info_need=True
        )
        # 如果你的模型需要 RGB 输入，再打开这一行
        # img_input = cv2.cvtColor(img_input, cv2.COLOR_BGR2RGB)
        my_input = np.expand_dims(img_input, axis=0)

        # 推理和后处理
        outputs = self.rknn_lite.inference([my_input])
        self.boxes, self.classes, self.scores = post_process(outputs)

        if self.boxes is None:
            return frame

        img_out = draw_detections(frame, self.boxes, self.scores, self.classes, self.ratio, self.pad)

        return img_out

    def release(self):
        self.rknn_lite.release()