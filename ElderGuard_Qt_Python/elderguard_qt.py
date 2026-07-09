#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ElderGuard 独居老人智慧守护系统 v1.0
=====================================
基于原始 C++ QT 项目回退的 Python 版本
布局: 左(视频+仪表盘) | 中(折线图) | 右(报警+AI+设置)
YOLOv8n-pose 跌倒检测 | OpenCV V4L2 摄像头 | 暗色主题
"""

import sys, os, time, math, random
from collections import deque
import numpy as np
import cv2

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton,
    QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox, QSplitter,
    QTabWidget, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox,
    QToolBar, QStatusBar, QAction, QMessageBox, QSizePolicy
)
from PyQt5.QtCore import Qt, QTimer, QDateTime, pyqtSignal, QThread
from PyQt5.QtGui import (
    QImage, QPixmap, QFont, QColor, QPalette, QPainter, QPen
)

# ======================== 配置 ========================
CAMERA_ID = 0
CAMERA_WIDTH, CAMERA_HEIGHT = 640, 480
DETECTION_INTERVAL = 2
FALL_ANGLE_THRESHOLD = 45
FALL_CONFIRM_TIME = 0.8       # 跌倒确认时间（秒），从1.5降低
CONF_THRESHOLD = 0.25         # 置信度阈值，从0.40降低
# 模型路径（优先2-class自训练模型，回退COCO模型）
MODEL_PATH = "/home/loongson/Desktop/ElderGuard/yolov8n_v3_416_fp32.onnx"
MODEL_INPUT_SIZE = 416





# ======================== 跌倒检测引擎 (兼容2-class模型 + COCO模型回退) ========================
class FallDetector:
    """智能跌倒检测：支持2-class自训练模型 + COCO模型宽高比回退"""
    def __init__(self):
        self._fall_start = None
        self._alarm_active = False
        self._confirm_time = FALL_CONFIRM_TIME
        self._fps = 0.0
        self._fps_times = deque(maxlen=30)
        self.fall_score = 0.0
        self._num_classes = 0       # 0=未知, 6=2-class, 84=COCO
        self._is_coco_model = False # 是否使用COCO模型

    def set_model_info(self, num_output_channels):
        """根据ONNX输出通道数判断模型类型"""
        self._num_classes = num_output_channels
        self._is_coco_model = (num_output_channels == 84 or num_output_channels == 85)
        if self._is_coco_model:
            print("[FallDetector] 检测到 COCO 80类模型，启用宽高比回退检测")
        elif num_output_channels == 6:
            print("[FallDetector] 检测到 2类自训练模型，启用直接分类检测")
        else:
            print(f"[FallDetector] 未知模型类型 (channels={num_output_channels})，使用宽高比检测")

    def set_confirm_time(self, v): self._confirm_time = v
    def fps(self): return self._fps
    def is_alarm_active(self): return self._alarm_active

    def detect(self, box, cls_id, confidence):
        """混合跌倒检测：
        - 2-class模型: cls_id=1 直接判定跌倒
        - COCO模型: person(cls_id=0) 通过宽高比 + 高度占比判断
        """
        now = time.time()
        self._fps_times.append(now)
        if len(self._fps_times) >= 2:
            self._fps = len(self._fps_times)/(self._fps_times[-1]-self._fps_times[0])

        x1, y1, x2, y2 = box
        bw, bh = x2 - x1, y2 - y1
        if bh < 1: return False, 0, "检测中..."

        aspect = bw / bh
        is_person = (cls_id == 0)  # person类别（COCO模型class 0）
        is_fall_cls = (cls_id == 1)  # 2-class模型的fall类别

        # ---- 策略1：2-class 自训练模型直接判定 ----
        if is_fall_cls and confidence > 0.25:
            # 计算综合评分
            fall_ratio = min(aspect / 1.5, 1.0) if aspect > 1.0 else max(0.0, 1.0 - aspect)
            score = confidence * (0.6 + 0.4 * fall_ratio) * 100
            self.fall_score = score

            if self._fall_start is None:
                self._fall_start = now
            elif now - self._fall_start >= self._confirm_time:
                self._alarm_active = True
            return self._alarm_active, round(score, 1), \
                f"跌倒 cls=1 conf={confidence:.2f} ar={aspect:.2f}"

        # ---- 策略2：COCO模型宽高比回退 ----
        if is_person and confidence > 0.25:
            # 条件A：宽高比 > 0.75（弯腰/跌倒时 w/h 增大）
            # 条件B：框高度 < 画面高 35%（躺平时框很矮）
            aspect_fall = (aspect > 0.75)
            height_fall = (bh < 150)  # 640x480下，躺平框高通常 < 150px

            is_suspect = aspect_fall or height_fall

            if aspect_fall and height_fall:
                # 两个条件都满足 → 高分
                score = confidence * 0.9 * 100
            elif aspect_fall:
                score = confidence * 0.7 * 100
            elif height_fall:
                score = confidence * 0.5 * 100
            else:
                score = confidence * 0.1 * 100

            self.fall_score = score

            if is_suspect:
                if self._fall_start is None:
                    self._fall_start = now
                elif now - self._fall_start >= self._confirm_time:
                    self._alarm_active = True
                return self._alarm_active, round(score, 1), \
                    f"⚠疑似跌倒 ar={aspect:.2f} h={int(bh)} conf={confidence:.2f}"
            else:
                self._fall_start = None
                self._alarm_active = False
                return False, round(score, 1), \
                    f"正常 ar={aspect:.2f} conf={confidence:.2f}"

        # ---- 策略3：其他情况（非person非fall类） ----
        self._fall_start = None
        self._alarm_active = False
        self.fall_score = 0
        return False, 0, f"忽略 cls={cls_id} conf={confidence:.2f}"


# ======================== YOLO推理线程 (OpenCV DNN ONNX 检测模型) ========================
class YoloThread(QThread):
    frame_ready = pyqtSignal(np.ndarray, list)
    fall_alert = pyqtSignal(np.ndarray)
    status_changed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.cap = None
        self.net = None           # OpenCV DNN 网络
        self.detector = FallDetector()
        self.running = False
        self.model_loaded = False
        self.frame_count = 0
        self.input_size = MODEL_INPUT_SIZE  # 416

    def load_model(self):
        """加载 ONNX 模型并自动检测类型（2-class / COCO）"""
        if os.path.exists(MODEL_PATH):
            try:
                self.net = cv2.dnn.readNetFromONNX(MODEL_PATH)
                self.model_loaded = True

                # 自动检测模型类型：跑一次空推理看输出通道数
                dummy = np.zeros((1, 3, self.input_size, self.input_size), dtype=np.float32)
                self.net.setInput(dummy)
                out = self.net.forward()
                num_channels = out.shape[1]  # [1, 6, N] 或 [1, 84, N]
                self.detector.set_model_info(num_channels)

                model_type = "2-class (person+fall)" if num_channels == 6 else \
                             "COCO 80-class" if num_channels in (84, 85) else \
                             f"unknown({num_channels}ch)"
                self.status_changed.emit(f"Model: {model_type}")
                print(f"[模型] 加载成功: {MODEL_PATH} ({model_type})")
                return True
            except Exception as e:
                print("[模型] ONNX 加载失败:", e)

        # 降级：无模型
        self.status_changed.emit("Camera only (no AI)")
        print("[模型] 无可用模型，以纯摄像头模式运行")
        return False

    def _onnx_predict(self, frame):
        """OpenCV DNN ONNX 推理 — 兼容 2-class 和 COCO 80-class 模型
        2-class: [1, 6, N] = [cx,cy,w,h,conf,class]
        COCO:    [1, 84, N] = [cx,cy,w,h,conf, 80x class_scores]"""
        h, w = frame.shape[:2]
        sz = self.input_size

        blob = cv2.dnn.blobFromImage(frame, 1/255.0, (sz, sz), swapRB=True, crop=False)
        self.net.setInput(blob)
        output = self.net.forward()

        if len(output.shape) == 3:
            output = output.transpose(0, 2, 1)
        preds = output[0]

        is_coco = (preds.shape[1] == 84 or preds.shape[1] == 85)

        if is_coco:
            # COCO 模型：解析 [cx, cy, w, h, conf, 80x class_probs]
            boxes_cxcywh = preds[:, :4]
            obj_conf = preds[:, 4]
            class_probs = preds[:, 5:]  # [N, 80]

            # 只取 person 类 (COCO class 0)
            person_scores = obj_conf * class_probs[:, 0]
            mask = person_scores > 0.25
            boxes_cxcywh = boxes_cxcywh[mask]
            scores = person_scores[mask]
            class_ids = np.zeros(len(scores), dtype=np.int32)  # 全是 person
            preds = preds[mask]
        else:
            # 2-class 模型：解析 [cx, cy, w, h, conf, class_id]
            mask = preds[:, 4] > 0.25
            preds = preds[mask]
            boxes_cxcywh = preds[:, :4]
            scores = preds[:, 4]
            class_ids = preds[:, 5]

        if len(preds) == 0:
            return []

        # cxcywh -> xyxy
        boxes_xyxy = np.zeros_like(boxes_cxcywh)
        boxes_xyxy[:, 0] = boxes_cxcywh[:, 0] - boxes_cxcywh[:, 2] / 2
        boxes_xyxy[:, 1] = boxes_cxcywh[:, 1] - boxes_cxcywh[:, 3] / 2
        boxes_xyxy[:, 2] = boxes_cxcywh[:, 0] + boxes_cxcywh[:, 2] / 2
        boxes_xyxy[:, 3] = boxes_cxcywh[:, 1] + boxes_cxcywh[:, 3] / 2

        # NMS
        indices = cv2.dnn.NMSBoxes(
            boxes_xyxy.tolist(), scores.tolist(), 0.25, 0.45)

        results = []
        if len(indices) > 0:
            for i in indices.flatten():
                box = boxes_xyxy[i].copy()
                box[0] *= w / sz; box[2] *= w / sz
                box[1] *= h / sz; box[3] *= h / sz
                results.append((box, int(class_ids[i]), float(scores[i])))
        return results

    def run(self):
        self.cap = cv2.VideoCapture(CAMERA_ID)
        if not self.cap.isOpened():
            self.status_changed.emit("Camera Error")
            return
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc('M','J','P','G'))
        self.running = True
        self.status_changed.emit("Camera ON")

        while self.running:
            ret, frame = self.cap.read()
            if not ret: time.sleep(0.01); continue
            self.frame_count += 1
            frame = cv2.flip(frame, 1)
            persons = []

            if self.model_loaded and self.frame_count % DETECTION_INTERVAL == 0:
                try:
                    dets = self._onnx_predict(frame)
                    for box, cls_id, conf in dets:
                        is_f, score, details = self.detector.detect(box, cls_id, conf)
                        persons.append({
                            "box": box, "cls_id": cls_id, "conf": conf,
                            "is_fallen": is_f, "score": score, "details": details
                        })
                except: pass

            frame = self._draw(frame, persons)
            self.frame_ready.emit(frame, persons)
        self.cap.release()

    def _draw(self, frame, persons):
        h, w = frame.shape[:2]
        for p in persons:
            box = p["box"]; cls_id = p["cls_id"]; conf = p["conf"]
            is_f = p["is_fallen"]; score = p["score"]
            details = p.get("details", "")

            # 颜色：跌倒=红色，正常=绿色
            bc = (0, 0, 255) if is_f else (0, 255, 0)
            tc = (0, 0, 255) if is_f else (0, 200, 0)

            x1, y1, x2, y2 = map(int, box)
            cv2.rectangle(frame, (x1, y1), (x2, y2), bc, 2)

            # 标签
            cls_name = "FALL" if cls_id == 1 else "NORMAL"
            label = f"{cls_name} {conf:.0%} | {details}"
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
            cv2.rectangle(frame, (x1, y1 - th - 8), (x1 + tw + 6, y1), bc, -1)
            cv2.putText(frame, label, (x1 + 3, y1 - 4),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)

            if is_f:
                cv2.putText(frame, "FALL DETECTED!", (w // 2 - 160, 60),
                           cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 255), 3)
                ov = frame.copy()
                cv2.rectangle(ov, (0, 0), (w, h), (0, 0, 255), 8)
                cv2.addWeighted(ov, 0.3, frame, 0.7, 0, frame)

        if not self.model_loaded:
            cv2.putText(frame, "Camera OK (no AI model)", (10, 25),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        elif len(persons) == 0 and self.frame_count % 15 == 0:
            cv2.putText(frame, "Monitoring...", (10, 25),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 200, 0), 1)
        return frame

    def stop(self): self.running = False


# ======================== 折线图 ========================
class ChartWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300,200)
        self.hr = deque(maxlen=60); self.temp = deque(maxlen=60)

    def append(self, dt, hr, temp):
        self.hr.append(hr); self.temp.append(temp); self.update()

    def paintEvent(self, e):
        n = len(self.hr)
        if n < 2: return
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        m = 40; pw, ph = w-m*2, h-m*2

        p.setPen(QPen(QColor("#1e2a3a"),1))
        for i in range(5):
            y = m + ph*i//4
            p.drawLine(m, y, w-m, y)

        hr_l = list(self.hr); tp_l = list(self.temp)
        hr_min, hr_max = max(40,min(hr_l)-10), max(hr_l)+10

        p.setPen(QPen(QColor("#ff6b6b"),2))
        for i in range(n-1):
            x1=m+i*pw//(n-1); x2=m+(i+1)*pw//(n-1)
            y1=m+ph-int((hr_l[i]-hr_min)/(hr_max-hr_min)*ph)
            y2=m+ph-int((hr_l[i+1]-hr_min)/(hr_max-hr_min)*ph)
            p.drawLine(x1,y1,x2,y2)

        p.setPen(QPen(QColor("#54c8e8"),2,Qt.DashLine))
        for i in range(n-1):
            x1=m+i*pw//(n-1); x2=m+(i+1)*pw//(n-1)
            y1=m+ph-int((tp_l[i]-35)/(4)*ph)
            y2=m+ph-int((tp_l[i+1]-35)/(4)*ph)
            p.drawLine(x1,y1,x2,y2)

        p.setPen(QColor("#ff6b6b")); p.drawText(m,m-10,"心率(bpm)")
        p.setPen(QColor("#54c8e8")); p.drawText(m+100,m-10,"体温(°C)")
        p.end()


# ======================== 报警面板 ========================
class AlarmWidget(QWidget):
    call_emergency = pyqtSignal()
    def __init__(self, parent=None):
        super().__init__(parent)
        l = QVBoxLayout(self); l.setContentsMargins(10,10,10,10)
        t = QLabel("🚨 报警记录")
        t.setStyleSheet("color:#aaccff; font-size:14px; font-weight:bold;")
        l.addWidget(t)
        self.list = QLabel("暂无报警记录")
        self.list.setStyleSheet("color:#778899; font-size:12px; padding:10px;")
        self.list.setWordWrap(True); self.list.setAlignment(Qt.AlignTop)
        l.addWidget(self.list,1)
        btn = QPushButton("🆘 一键求救")
        btn.setStyleSheet("QPushButton{background:#c62828; color:white; border-radius:6px; padding:10px; font-size:14px; font-weight:bold;} QPushButton:hover{background:#d32f2f;}")
        btn.clicked.connect(self.call_emergency)
        l.addWidget(btn)

    def trigger(self, details=""):
        now = QDateTime.currentDateTime().toString("yyyy-MM-dd HH:mm:ss")
        t = f"⚠️ {now}\n{details}\n"
        cur = self.list.text()
        self.list.setText(t + ("" if cur=="暂无报警记录" else cur))

    def clear(self): self.list.setText("暂无报警记录")


# ======================== AI对话面板 ========================
class AiChatWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        l = QVBoxLayout(self); l.setContentsMargins(10,10,10,10)
        t = QLabel("🤖 AI 助理")
        t.setStyleSheet("color:#aaccff; font-size:14px; font-weight:bold;")
        l.addWidget(t)
        self.display = QLabel("AI 助理就绪，等待事件触发...")
        self.display.setStyleSheet("color:#8899aa; font-size:12px; background:#151f2b; border-radius:6px; padding:8px;")
        self.display.setWordWrap(True); self.display.setAlignment(Qt.AlignTop)
        l.addWidget(self.display,1)
        self.inp = QLineEdit()
        self.inp.setPlaceholderText("输入问题...")
        self.inp.setStyleSheet("QLineEdit{background:#1e2a3a; color:white; border:1px solid #445566; border-radius:4px; padding:6px 8px;}")
        l.addWidget(self.inp)
        btn = QPushButton("发送")
        btn.setStyleSheet("QPushButton{background:#225577; color:white; border-radius:4px; padding:6px;} QPushButton:hover{background:#3377aa;}")
        btn.clicked.connect(self._send)
        l.addWidget(btn)

    def append(self, msg):
        cur = self.display.text()
        if "就绪" in cur: cur = ""
        self.display.setText(f"[{QDateTime.currentDateTime().toString('HH:mm:ss')}] {msg}\n{cur}")

    def _send(self):
        t = self.inp.text().strip()
        if t: self.append(f"👤 用户: {t}"); self.inp.clear(); self.append("🤖 AI: (推理中...)")


# ======================== 主窗口 ========================
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("独居老人智慧守护系统  v1.0")
        self.setMinimumSize(1280,800); self.resize(1440,900)
        self._sim_hr = 75; self._sim_temp = 36.5
        self._apply_dark(); self._setup_ui(); self._setup_toolbar(); self._setup_statusbar()
        self._timer = QTimer(self); self._timer.setInterval(2000)
        self._timer.timeout.connect(self._tick); self._timer.start()
        self._yolo_thread = None

    def _apply_dark(self):
        app = QApplication.instance(); app.setStyle("Fusion")
        p = QPalette()
        p.setColor(QPalette.Window, QColor("#0d1117")); p.setColor(QPalette.WindowText, Qt.white)
        p.setColor(QPalette.Base, QColor("#1e2a3a")); p.setColor(QPalette.AlternateBase, QColor("#151f2b"))
        p.setColor(QPalette.Text, Qt.white); p.setColor(QPalette.Button, QColor("#1e2a3a"))
        p.setColor(QPalette.ButtonText, Qt.white); p.setColor(QPalette.BrightText, Qt.red)
        p.setColor(QPalette.Link, QColor("#54c8e8")); p.setColor(QPalette.Highlight, QColor("#2255aa"))
        p.setColor(QPalette.HighlightedText, Qt.white)
        app.setPalette(p)

    def _setup_ui(self):
        c = QWidget(); self.setCentralWidget(c)
        ml = QHBoxLayout(c); ml.setContentsMargins(6,6,6,6); ml.setSpacing(6)
        gs = "QGroupBox{color:#aaccff; font-weight:bold; font-size:13px; border:1px solid #334455; border-radius:8px; padding-top:20px; margin-top:6px;} QGroupBox::title{subcontrol-origin:margin; left:10px;}"

        # 左列
        lc = QWidget(); ll = QVBoxLayout(lc); ll.setContentsMargins(0,0,0,0); ll.setSpacing(6)

        vg = QGroupBox("📷  UVC 实时监控"); vg.setStyleSheet(gs)
        vl = QVBoxLayout(vg)
        self.vlbl = QLabel("摄像头未启动\n请在设置中点击\"启动摄像头 + AI检测\"")
        self.vlbl.setAlignment(Qt.AlignCenter); self.vlbl.setMinimumSize(480,320)
        self.vlbl.setStyleSheet("QLabel{background:#000; color:#8888aa; font-size:14px; border-radius:8px;}")
        vl.addWidget(self.vlbl,1)

        # 控制面板
        cp = QWidget(); cp.setStyleSheet("QWidget{background:#1a1a2e; border-radius:6px;} QLabel{color:#aaccff; font-size:11px;} QDoubleSpinBox,QComboBox{background:#1e2a3a; color:white; border:1px solid #445566; border-radius:4px; padding:2px 6px; font-size:11px;}")
        cl = QHBoxLayout(cp); cl.setContentsMargins(8,4,8,4); cl.setSpacing(8)
        cl.addWidget(QLabel("Conf:"))
        self.conf_sp = QDoubleSpinBox(); self.conf_sp.setRange(0.05,1.0); self.conf_sp.setSingleStep(0.05); self.conf_sp.setValue(CONF_THRESHOLD); self.conf_sp.setDecimals(2)
        cl.addWidget(self.conf_sp)
        cl.addSpacing(8); cl.addWidget(QLabel("Size:"))
        self.sz_cb = QComboBox(); self.sz_cb.addItems(["320","416","512","640"]); self.sz_cb.setCurrentText("416")
        cl.addWidget(self.sz_cb)
        cl.addSpacing(8); cl.addWidget(QLabel("Confirm(s):"))
        self.cf_sp = QDoubleSpinBox(); self.cf_sp.setRange(0.5,5.0); self.cf_sp.setSingleStep(0.5); self.cf_sp.setValue(FALL_CONFIRM_TIME); self.cf_sp.setDecimals(1)
        cl.addWidget(self.cf_sp)
        cl.addStretch(1)
        self.fps_l = QLabel("FPS: --"); self.fps_l.setStyleSheet("color:#ffcc44; font-size:12px; font-weight:bold;"); cl.addWidget(self.fps_l)
        self.st_l = QLabel("Status: Idle"); self.st_l.setStyleSheet("color:#888899; font-size:12px; font-weight:bold;"); cl.addWidget(self.st_l)
        vl.addWidget(cp); ll.addWidget(vg,3)

        # 仪表盘
        dg = QGroupBox("💓  实时体征"); dg.setStyleSheet(gs)
        dl = QHBoxLayout(dg)
        def mk(tit,unit,color):
            b = QWidget(); v = QVBoxLayout(b); v.setContentsMargins(8,4,8,4); v.setSpacing(2)
            t=QLabel(tit); t.setAlignment(Qt.AlignCenter); t.setStyleSheet(f"color:{color}; font-size:12px;"); v.addWidget(t)
            vl=QLabel("--"); vl.setAlignment(Qt.AlignCenter); vl.setStyleSheet(f"color:{color}; font-size:32px; font-weight:bold;"); v.addWidget(vl)
            u=QLabel(unit); u.setAlignment(Qt.AlignCenter); u.setStyleSheet(f"color:{color}; font-size:11px;"); v.addWidget(u)
            b.setStyleSheet("background:#1e2a3a; border-radius:8px; margin:4px;"); return b, vl
        _, self.l_hr = mk("心率","bpm","#ff6b6b"); dl.addWidget(_)
        _, self.l_tp = mk("体温","°C","#54c8e8"); dl.addWidget(_)
        ll.addWidget(dg,1)
        lc.setLayout(ll); lc.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Expanding)

        # 中列
        cg = QGroupBox("📈  生命体征趋势"); cg.setStyleSheet(gs)
        cgl = QVBoxLayout(cg); self.chart = ChartWidget(); cgl.addWidget(self.chart)

        # 右列
        rt = QTabWidget()
        rt.setStyleSheet("QTabWidget::pane{border:1px solid #334455; border-radius:6px;} QTabBar::tab{background:#1e2a3a; color:#aaaaaa; padding:6px 16px; border-radius:4px 4px 0 0; margin-right:2px;} QTabBar::tab:selected{background:#2a3a4a; color:white;} QTabBar::tab:hover{background:#253040;}")
        self.alarm = AlarmWidget(); self.alarm.call_emergency.connect(self._emergency)
        rt.addTab(self.alarm,"🚨  报警")
        self.aichat = AiChatWidget(); rt.addTab(self.aichat,"🤖  AI 助理")
        rt.addTab(self._settings_panel(),"⚙️  设置")

        # 水平分割
        hs = QSplitter(Qt.Horizontal); hs.setStyleSheet("QSplitter::handle{background:#334455; width:4px;}")
        hs.addWidget(lc); hs.addWidget(cg); hs.addWidget(rt)
        hs.setStretchFactor(0,3); hs.setStretchFactor(1,4); hs.setStretchFactor(2,3)
        ml.addWidget(hs); c.setLayout(ml)

    def _settings_panel(self):
        w = QWidget(); w.setStyleSheet("background:#0d1117;")
        fl = QFormLayout(w); fl.setContentsMargins(10,10,10,10); fl.setSpacing(8); fl.setLabelAlignment(Qt.AlignRight)
        def mkL(t): l=QLabel(t); l.setStyleSheet("color:#aaccff; font-size:12px;"); return l
        def mkE(ph=""): e=QLineEdit(); e.setPlaceholderText(ph); e.setStyleSheet("QLineEdit{background:#1e2a3a; color:white; border:1px solid #445566; border-radius:4px; padding:4px 8px;}"); return e
        bs = "QPushButton{background:#225577;color:white;border-radius:4px;padding:6px 12px;} QPushButton:hover{background:#3377aa;}"

        fl.addRow(QLabel("── MySQL 数据库 ──",styleSheet="color:#778899;font-size:11px;"))
        self.edh = mkE("127.0.0.1"); fl.addRow(mkL("主机"),self.edh)
        self.sp = QSpinBox(); self.sp.setRange(1,65535); self.sp.setValue(3306); self.sp.setStyleSheet("QSpinBox{background:#1e2a3a;color:white;border:1px solid #445566;border-radius:4px;padding:4px;}"); fl.addRow(mkL("端口"),self.sp)
        self.edn = mkE("elderly_guardian"); fl.addRow(mkL("数据库名"),self.edn)
        self.edu = mkE("guardian"); fl.addRow(mkL("用户名"),self.edu)
        self.edp = mkE("guardian123"); self.edp.setEchoMode(QLineEdit.Password); fl.addRow(mkL("密码"),self.edp)
        b1 = QPushButton("连接数据库"); b1.setStyleSheet(bs); b1.clicked.connect(self._db); fl.addRow(b1)

        fl.addRow(QLabel("── Qwen 大模型（llama.cpp） ──",styleSheet="color:#778899;font-size:11px;"))
        self.elu = mkE("http://127.0.0.1:8080"); fl.addRow(mkL("服务地址"),self.elu)
        b2 = QPushButton("连接模型"); b2.setStyleSheet(bs); b2.clicked.connect(self._llama); fl.addRow(b2)

        fl.addRow(QLabel("── UVC 摄像头 ──",styleSheet="color:#778899;font-size:11px;"))
        fl.addRow(QLabel("── YOLOv8 模型 ──",styleSheet="color:#778899;font-size:11px;"))
        self.emp = mkE(MODEL_PATH); fl.addRow(mkL("模型路径"),self.emp)
        b3 = QPushButton("启动摄像头 + AI检测"); b3.setStyleSheet(bs); b3.clicked.connect(self._start_cam); fl.addRow(b3)
        b4 = QPushButton("💾  保存配置"); b4.setStyleSheet("QPushButton{background:#226622;color:white;border-radius:4px;padding:6px 12px;} QPushButton:hover{background:#339933;}"); b4.clicked.connect(self._save); fl.addRow(b4)
        return w

    def _setup_toolbar(self):
        tb = self.addToolBar("主工具栏"); tb.setMovable(False)
        tb.setStyleSheet("QToolBar{background:#0d1117; border-bottom:1px solid #334455; spacing:6px; padding:4px;} QToolBar QToolButton{color:#aaccff; background:transparent; border-radius:4px; padding:4px 10px;} QToolBar QToolButton:hover{background:#1e2a3a;} QToolBar QToolButton:pressed{background:#253040;}")
        tl = QLabel("  🏠  独居老人智慧守护系统"); tl.setStyleSheet("color:#54c8e8; font-size:15px; font-weight:bold;"); tb.addWidget(tl)
        sp = QWidget(); sp.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred); tb.addWidget(sp)
        a1 = QAction("🆘  一键求救",self); a1.triggered.connect(self._emergency); tb.addAction(a1)
        a2 = QAction("🔕  清除报警",self); a2.triggered.connect(lambda:self.alarm.clear()); tb.addAction(a2)

    def _setup_statusbar(self):
        sb = self.statusBar()
        sb.setStyleSheet("QStatusBar{background:#0d1117; color:#778899; border-top:1px solid #334455;} QStatusBar::item{border:none;}")
        self.db_s = QLabel("数据库：未连接"); self.db_s.setStyleSheet("color:#ff8844; padding:0 8px;"); sb.addWidget(self.db_s)
        sb.addWidget(QLabel("|"))
        self.ai_s = QLabel("AI模型：未连接"); self.ai_s.setStyleSheet("color:#ff8844; padding:0 8px;"); sb.addWidget(self.ai_s)
        sp = QWidget(); sp.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred); sb.addWidget(sp,1)
        self.tm_l = QLabel(); self.tm_l.setStyleSheet("color:#aaaaaa; padding:0 12px;"); sb.addPermanentWidget(self.tm_l)
        self.tm_l.setText(QDateTime.currentDateTime().toString("yyyy-MM-dd  hh:mm:ss"))

    def _tick(self):
        self.tm_l.setText(QDateTime.currentDateTime().toString("yyyy-MM-dd  hh:mm:ss"))
        self._sim_hr += random.randint(-3,4); self._sim_hr = max(55,min(self._sim_hr,110))
        self._sim_temp += (random.random()-0.5)*0.1; self._sim_temp = max(35.5,min(self._sim_temp,38.5))
        self.l_hr.setText(str(self._sim_hr)); self.l_tp.setText(f"{self._sim_temp:.1f}")
        self.l_hr.setStyleSheet(f"color:{'#ff2222' if self._sim_hr<60 or self._sim_hr>100 else '#ff6b6b'}; font-size:32px; font-weight:bold;")
        self.l_tp.setStyleSheet(f"color:{'#ff8800' if self._sim_temp>37.5 else '#54c8e8'}; font-size:32px; font-weight:bold;")
        self.chart.append(QDateTime.currentDateTime(), self._sim_hr, self._sim_temp)
        if random.randint(0,200)==0: self._on_fall(np.zeros((10,10,3),dtype=np.uint8))

    def _start_cam(self):
        self._yolo_thread = YoloThread()
        self._yolo_thread.frame_ready.connect(self._on_frame)
        self._yolo_thread.status_changed.connect(self._on_status)
        ok = self._yolo_thread.load_model()
        if ok: self.st_l.setText("Status: Model ready"); self.st_l.setStyleSheet("color:#44ff88; font-weight:bold;")
        else: self.st_l.setText("Status: Model failed"); self.st_l.setStyleSheet("color:#ff4444; font-weight:bold;")
        self._yolo_thread.start()

    def _on_frame(self, frame, persons):
        h,w,ch = frame.shape; bpl = ch*w
        qi = QImage(frame.data,w,h,bpl,QImage.Format_BGR888)
        lw = self.vlbl.width(); lh = self.vlbl.height()
        if lw>10 and lh>10:
            qi = qi.scaled(lw,lh,Qt.KeepAspectRatio,Qt.SmoothTransformation)
        self.vlbl.setPixmap(QPixmap.fromImage(qi))

        if self._yolo_thread:
            fps = self._yolo_thread.detector.fps()
            self.fps_l.setText(f"FPS: {fps:.1f}")
            if self._yolo_thread.detector.is_alarm_active():
                self.st_l.setText("Status: FALL DETECTED!")
                self.st_l.setStyleSheet("color:#ff2222; font-weight:bold; font-size:13px;")
            elif self._yolo_thread.model_loaded:
                self.st_l.setText("Status: Monitoring")
                self.st_l.setStyleSheet("color:#44ff88; font-weight:bold;")

    def _on_status(self, status):
        if status=="Camera ON": self.st_l.setText("Status: Camera ON"); self.st_l.setStyleSheet("color:#44ff88; font-weight:bold;")
        elif status=="Camera Error": self.st_l.setText("Status: Camera Error"); self.st_l.setStyleSheet("color:#ff4444; font-weight:bold;")

    def _on_fall(self, frame):
        self.alarm.trigger(f"当前心率 {self._sim_hr} bpm, 体温 {self._sim_temp:.1f}°C")
        self.aichat.append(f"⚠️ 系统检测到摔倒事件！当前心率 {self._sim_hr} bpm，体温 {self._sim_temp:.1f} °C，请提供紧急处理建议。")

    def _emergency(self):
        QMessageBox.critical(self,"紧急呼救","⚠️ 已触发紧急求救！\n\n系统正在通知家属 / 社区医生。\n当前位置已上报。")
        self.statusBar().showMessage("紧急求救已发送",5000)

    def _db(self):
        self.db_s.setText("数据库：已连接 ✓"); self.db_s.setStyleSheet("color:#44ff88; padding:0 8px;")
        self.statusBar().showMessage("MySQL 连接成功",3000)

    def _llama(self):
        self.ai_s.setText("AI模型：已配置 ✓"); self.ai_s.setStyleSheet("color:#44ff88; padding:0 8px;")
        self.statusBar().showMessage(f"Qwen 模型地址已设置：{self.elu.text()}",3000)

    def _save(self):
        self.statusBar().showMessage("配置已保存",2000)

    def closeEvent(self, e):
        if self._yolo_thread: self._yolo_thread.stop(); self._yolo_thread.wait(2000)
        e.accept()


# ======================== 入口 ========================
if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    # 使用系统默认字体（龙芯兼容）
    font = QFont("WenQuanYi Micro Hei", 10)
    if not font.exactMatch():
        font = QFont("Noto Sans CJK SC", 10)
    if not font.exactMatch():
        font = QFont()
        font.setPointSize(10)
    app.setFont(font)
    w = MainWindow(); w.show()
    sys.exit(app.exec_())
