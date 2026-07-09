#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YOLOv8n Fall Detection - Qt GUI
Qt binding: PyQt5 (preferred) or PySide6 (fallback)
Backend: OpenCV DNN (no onnxruntime needed)
Run: python3 fall_detect_qt.py
"""

import os
import sys
import time
import argparse
import numpy as np

# ---- Qt binding detection ----
QT_LIB = None
try:
    from PyQt5.QtCore import QThread, pyqtSignal, Qt
    from PyQt5.QtGui import QImage, QPixmap
    from PyQt5.QtWidgets import (
        QApplication, QMainWindow, QLabel, QPushButton,
        QComboBox, QVBoxLayout, QHBoxLayout,
        QWidget, QGroupBox, QDoubleSpinBox, QFileDialog, QStatusBar
    )
    QT_LIB = "PyQt5"
    print("[Qt] Using PyQt5")
except ImportError:
    try:
        from PySide6.QtCore import QThread, Signal as pyqtSignal, Qt
        from PySide6.QtGui import QImage, QPixmap
        from PySide6.QtWidgets import (
            QApplication, QMainWindow, QLabel, QPushButton,
            QComboBox, QVBoxLayout, QHBoxLayout,
            QWidget, QGroupBox, QDoubleSpinBox, QFileDialog, QStatusBar
        )
        QT_LIB = "PySide6"
        print("[Qt] Using PySide6")
    except ImportError:
        print("ERROR: no Qt binding (PyQt5 or PySide6)")
        sys.exit(1)

try:
    import cv2
except ImportError:
    print("ERROR: no OpenCV")
    sys.exit(1)

# ---- constants ----
CLASS_NAMES  = {0: "standing", 1: "fallen"}
CLASS_COLOR  = {0: (0,255,0), 1: (0,0,255)}
IOU_THRESH  = 0.45
CONF_DEFAULT = 0.4
IMGSZ_DEFAULT = 416
FALL_CONFIRM_D = 1.5

def letterbox(img, ns, color=(114,114,114)):
    h0,w0 = img.shape[:2]
    if isinstance(ns, int): ns = (ns,ns)
    r = min(ns[0]/h0, ns[1]/w0)
    nw,nh = int(round(w0*r)), int(round(h0*r))
    pw,ph = ns[1]-nw, ns[0]-nh
    pl,pt = pw//2, ph//2
    pr,pb = pw-pl, ph-pt
    img = cv2.resize(img,(nw,nh),interpolation=cv2.INTER_LINEAR)
    img = cv2.copyMakeBorder(img,pt,pb,pl,pr,cv2.BORDER_CONSTANT,value=color)
    return img, r, (pl,pt)

def decode(out, ct, it, nc=2):
    if out.ndim==3: out=out[0]
    out=out.T
    boxes=out[:,:4]; logits=out[:,4:]
    ci=np.argmax(logits,axis=1)
    cf=logits[np.arange(logits.shape[0]),ci]
    m=cf>ct; boxes=boxes[m]; cf=cf[m]; ci=ci[m]
    if len(boxes)==0: return []
    dp=1.0/(1.0+np.exp(-cf))
    xyxy=np.zeros_like(boxes)
    xyxy[:,0]=boxes[:,0]-boxes[:,2]/2
    xyxy[:,1]=boxes[:,1]-boxes[:,3]/2
    xyxy[:,2]=boxes[:,0]+boxes[:,2]/2
    xyxy[:,3]=boxes[:,1]+boxes[:,3]/2
    det=[]
    for c in range(nc):
        idx=np.where(ci==c)[0]
        if len(idx)==0: continue
        cb=xyxy[idx]; cs=cf[idx]; cp=dp[idx]
        x1,y1,x2,y2=cb[:,0],cb[:,1],cb[:,2],cb[:,3]
        area=(x2-x1)*(y2-y1)
        order=cs.argsort()[::-1]; keep=[]
        while order.size>0:
            i=order[0]; keep.append(i)
            xx1=np.maximum(x1[i],x1[order[1]:])
            yy1=np.maximum(y1[i],y1[order[1]:])
            xx2=np.minimum(x2[i],x2[order[1]:])
            yy2=np.minimum(y2[i],y2[order[1]:])
            iw=np.maximum(0.0,xx2-xx1)
            ih=np.maximum(0.0,yy2-yy1)
            inter=iw*ih
            iou=inter/(area[i]+area[order[1]:]-inter+1e-6)
            order=order[1:][iou<=it]
        for k in keep:
            det.append((float(cb[k][0]),float(cb[k][1]),float(cb[k][2]),float(cb[k][3]),
                       float(cs[k]),int(c),float(cp[k])))
    return det

class InfThread(QThread):
    sig = pyqtSignal(object, float, int, bool)
    def __init__(s, w, src=0, c=0.4, sz=416, fs=1.5):
        super().__init__()
        s.w,s.src,s.c,s.sz,s.fs = w,src,c,sz,fs
        s.running,s.net,s.cap = False,None,None
    def run(s):
        if not os.path.exists(s.w): print("ERR: model not found:", s.w); return
        try:
            s.net=cv2.dnn.readNetFromONNX(s.w)
            s.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
            s.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
            print("[OK] Model loaded:", s.w)
        except Exception as e: print("ERR: model load", e); return
        src = int(s.src) if str(s.src).isdigit() else s.src
        s.cap = cv2.VideoCapture(src)
        if not s.cap.isOpened(): print("ERR: camera"); return
        print(f"[cam] {int(s.cap.get(3))}x{int(s.cap.get(4))}")
        s.running=True; fall_st=None; alarm=False; fps_sm=0.0; tt=0.0; itup=(s.sz,s.sz)
        has_pa=False
        try:
            import subprocess
            subprocess.run(["which","paplay"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
            has_pa=True
        except: pass
        while s.running:
            ret,frame = s.cap.read()
            if not ret: break
            t0=time.time()
            rgb=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)
            inp,r,(pl,pt)=letterbox(rgb,itup)
            blob=inp.astype(np.float32)/255.0
            blob=blob.transpose(2,0,1)[None]
            s.net.setInput(blob); out=s.net.forward()
            dets=decode(out,s.c,IOU_THRESH)
            do=[]
            for a1,b1,c1,d1,e1,f1,g1 in dets:
                do.append(((a1-pl)/r,(b1-pt)/r,(c1-pl)/r,(d1-pt)/r,e1,f1,g1))
            t1=time.time(); fps=1.0/max(1e-3,t1-t0); fps_sm=fps_sm*0.9+fps*0.1
            ann=frame.copy(); npers=0; fdet=False
            for x1,y1,x2,y2,conf,cls,prob in do:
                x1i,y1i,x2i,y2i=int(x1),int(y1),int(x2),int(y2)
                col=CLASS_COLOR.get(cls,(255,255,255))
                cv2.rectangle(ann,(x1i,y1i),(x2i,y2i),col,2)
                txt=f"{CLASS_NAMES.get(cls,chr(63))} {prob:.2f}"
                (tw,th),_ = cv2.getTextSize(txt,cv2.FONT_HERSHEY_SIMPLEX,0.6,2)
                cv2.rectangle(ann,(x1i,y1i-th-6),(x1i+tw,y1i),col,-1)
                cv2.putText(ann,txt,(x1i,y1i-4),cv2.FONT_HERSHEY_SIMPLEX,0.6,(255,255,255),2)
                npers+=1
                if cls==1: fdet=True
            now=time.time()
            if fdet:
                if fall_st is None: fall_st=now
                elif (now-fall_st)>=s.fs and not alarm:
                    alarm=True; print(f"[{now:.1f}] FALL!")
                    try:
                        print(chr(7),end="",flush=True)
                        if has_pa and (now-tt)>2:
                            import subprocess
                            subprocess.Popen(["paplay","/usr/share/sounds/freedesktop/stereo/bell.oga"],
                                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                            tt=now
                    except: pass
            else: fall_st=None; alarm=False
            cv2.rectangle(ann,(0,0),(420,80),(0,0,0),-1)
            cv2.putText(ann,f"FPS: {fps_sm:.1f}",(10,25),cv2.FONT_HERSHEY_SIMPLEX,0.6,(0,255,255),2)
            cv2.putText(ann,f"PERS: {npers}",(10,50),cv2.FONT_HERSHEY_SIMPLEX,0.6,(0,255,255),2)
            st="FALL!" if alarm else "OK"
            sc=(0,0,255) if alarm else (0,255,0)
            cv2.putText(ann,f"STATUS: {st}",(10,75),cv2.FONT_HERSHEY_SIMPLEX,0.6,sc,2)
            hi,wi=ann.shape[:2]
            if alarm and int(now*4)%2==0: cv2.rectangle(ann,(0,0),(wi-1,hi-1),(0,0,255),6)
            s.sig.emit(ann,fps_sm,npers,alarm)
            el=time.time()-t0
            if el<0.015: time.sleep(0.015-el)
        if s.cap: s.cap.release()
        print("[thread] stopped")
    def stop(s):
        s.running=False; s.wait(3000)

class MW(QMainWindow):
    def __init__(s,w,src=0,c=0.4,sz=416,fs=1.5):
        super().__init__()
        s.w,s.src,s.c,s.sz,s.fs = w,src,c,sz,fs
        s.th=None
        s.init_ui()
    def init_ui(s):
        s.setWindowTitle("YOLOv8n Fall Detection - Qt")
        s.setGeometry(100,100,1000,700)
        s.vl = QLabel("Click START to begin")
        s.vl.setAlignment(Qt.AlignCenter)
        s.vl.setStyleSheet("QLabel{background:black;color:white;font-size:16px;}")
        s.vl.setMinimumSize(640,480)
        cp = QGroupBox("Controls")
        cl = QVBoxLayout()
        cl.addWidget(QLabel("Conf threshold:"))
        s.cs = QDoubleSpinBox(); s.cs.setRange(0.05,1.0); s.cs.setSingleStep(0.05); s.cs.setValue(s.c)
        s.cs.valueChanged.connect(s.on_c); cl.addWidget(s.cs)
        cl.addWidget(QLabel("Img size:"))
        s.ic = QComboBox(); s.ic.addItems(["320","416","512","640"]); s.ic.setCurrentText(str(s.sz))
        s.ic.currentTextChanged.connect(s.on_sz); cl.addWidget(s.ic)
        cl.addWidget(QLabel("Fall confirm (s):"))
        s.fs_spin = QDoubleSpinBox(); s.fs_spin.setRange(0.5,5.0); s.fs_spin.setSingleStep(0.5); s.fs_spin.setValue(s.fs)
        s.fs_spin.valueChanged.connect(s.on_fs); cl.addWidget(s.fs_spin)
        cl.addSpacing(15)
        s.btn_start = QPushButton("START")
        s.btn_start.clicked.connect(s.start)
        s.btn_stop = QPushButton("STOP")
        s.btn_stop.clicked.connect(s.stop)
        s.btn_stop.setEnabled(False)
        cl.addWidget(s.btn_start); cl.addWidget(s.btn_stop)
        cl.addSpacing(15)
        s.btn_file = QPushButton("Open Video")
        s.btn_file.clicked.connect(s.on_file)
        cl.addWidget(s.btn_file)
        cl.addStretch(1); cp.setLayout(cl)
        s.lf = QLabel("FPS: --")
        s.ln = QLabel("PERS: --")
        s.la = QLabel("STATUS: stopped")
        s.la.setStyleSheet("color:gray;font-weight:bold;")
        sbw = QWidget(); sl = QHBoxLayout(sbw)
        sl.addWidget(s.lf); sl.addWidget(s.ln); sl.addStretch(1); sl.addWidget(s.la)
        mw = QWidget(); ml = QHBoxLayout(mw)
        ml.addWidget(s.vl,stretch=1); ml.addWidget(cp)
        vl = QVBoxLayout()
        vl.addLayout(ml); vl.addWidget(sbw)
        s.setCentralWidget(mw)
        s.sb = QStatusBar(); s.setStatusBar(s.sb)
        s.sb.showMessage(f"Model: {os.path.basename(s.w)} | Qt: {QT_LIB}")
    def on_frame(s,frame,fps,n,alarm):
        if frame is None: return
        h,w = frame.shape[:2]
        rgb = cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)
        qi = QImage(rgb.data,w,h,w*3,QImage.Format_RGB888)
        pm = QPixmap.fromImage(qi)
        sc = pm.scaled(s.vl.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation)
        s.vl.setPixmap(sc)
        s.lf.setText(f"FPS: {fps:.1f}"); s.ln.setText(f"PERS: {n}")
        if alarm:
            s.la.setText("STATUS: FALL!"); s.la.setStyleSheet("color:red;font-weight:bold;")
        else:
            s.la.setText("STATUS: OK"); s.la.setStyleSheet("color:green;font-weight:bold;")
    def start(s):
        if s.th and s.th.isRunning(): return
        s.btn_start.setEnabled(False); s.btn_stop.setEnabled(True)
        s.vl.setText("Starting..."); s.sb.showMessage("Starting...")
        s.th = InfThread(s.w,s.src,s.c,s.sz,s.fs)
        s.th.sig.connect(s.on_frame)
        s.th.finished.connect(s.on_fin)
        s.th.start()
        s.sb.showMessage("Running...")
    def stop(s):
        if s.th: s.th.stop(); s.th=None
        s.btn_start.setEnabled(True); s.btn_stop.setEnabled(False)
        s.sb.showMessage("Stopped"); s.la.setText("STATUS: stopped")
    def on_fin(s):
        s.btn_start.setEnabled(True); s.btn_stop.setEnabled(False)
        s.sb.showMessage("Thread finished"); s.vl.setText("Stopped")
    def on_c(s,v): s.c=v
    def on_sz(s,t): s.sz=int(t)
    def on_fs(s,v): s.fs=v
    def on_file(s):
        fn,_ = QFileDialog.getOpenFileName(s,"Open Video","","Video (*.mp4 *.avi *.mov)")
        if fn: s.stop(); s.src=fn; s.start()
    def closeEvent(s,e):
        s.stop(); e.accept()

def main():
    pa = argparse.ArgumentParser()
    pa.add_argument("--source",default="0",help="camera id or video path")
    pa.add_argument("--weights",default="./yolov8n_416x416_fp32.onnx",help="ONNX model")
    pa.add_argument("--conf",type=float,default=CONF_DEFAULT)
    pa.add_argument("--imgsz",type=int,default=IMGSZ_DEFAULT)
    pa.add_argument("--fall-confirm-sec",type=float,default=FALL_CONFIRM_D)
    args = pa.parse_args()
    w = args.weights
    if not os.path.exists(w):
        c = os.path.join(os.path.dirname(os.path.abspath(__file__)),os.path.basename(w))
        if os.path.exists(c): w=c
        else: print("ERROR: model not found:", w); sys.exit(1)
    app = QApplication(sys.argv)
    win = MW(w,args.source,args.conf,args.imgsz,args.fall_confirm_sec)
    win.show()
    rc = app.exec_() if QT_LIB=="PyQt5" else app.exec()
    sys.exit(rc)

if __name__=="__main__":
    main()
