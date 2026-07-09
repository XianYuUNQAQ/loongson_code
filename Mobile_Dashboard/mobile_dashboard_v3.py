#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ElderGuard Mobile Dashboard v3
===============================
新增: 摔倒/按钮报警自动拨打联系人电话
      - 检测到摔倒或按钮报警后自动弹出拨号确认弹窗
      - 10秒倒计时自动拨打紧急联系人
      - 支持手动立即拨打/取消
      - tel: 协议调用手机系统拨号
端口: 5000
手机访问: http://192.168.1.103:5000
"""

import json
import time
import threading
import subprocess
import os
import pymysql
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

# ========== 配置 ==========
MYSQL_HOST = "127.0.0.1"
MYSQL_PORT = 3306
MYSQL_USER = "guardian"
MYSQL_PASS = "guardian123"
MYSQL_DB   = "elderly_guardian"
PORT       = 5000
LOG_PATH   = "/tmp/mobile_dashboard.log"

# 摄像头配置
ENABLE_CAMERA = True   # 启用独立摄像头（ffmpeg 写入独立文件，不与 QT 冲突）
CAMERA_DEV    = "/dev/video0"
CAMERA_SNAP   = "/tmp/camera_snap.jpg"           # QT ElderGuard 写入的 snap（回退用）
CAMERA_SNAP_MOBILE = "/tmp/mobile_camera_snap.jpg"  # mobile_dashboard 自己的 snap
CAMERA_FPS    = 5
CAMERA_QUALITY = 10
CAMERA_RES    = "320x240"

# 紧急联系电话
EMERGENCY_PHONE = "18852932360"

# 报警阈值
ALARM_CONFIG = {
    "mq2_alarm":     True,
    "sw420":         True,
    "heart_rate_min": 40,
    "heart_rate_max": 130,
    "spo2_min":      90,
    "temp_min":      0.0,
    "temp_max":      45.0,
}

# ========== 全局状态 ==========
camera_running = False
camera_process = None
latest_btn_alarm = None  # 最新的按钮报警 {"type":..., "status":..., "ts":..., "received_at":...}
latest_sw420      = None  # 最新的 SW420 数据 {"sw_intensity":..., "ts":..., "received_at":...}
latest_fusion     = None  # 最新的融合检测结果 {"fusion_score":..., "yolo_fall_score":..., ...}
fusion_status_file = "/tmp/fusion_status.json"  # fusion_detector 写入的状态文件

def log(msg):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a") as f:
            f.write(line + "\n")
    except:
        pass

def get_db():
    return pymysql.connect(
        host=MYSQL_HOST, port=MYSQL_PORT,
        user=MYSQL_USER, password=MYSQL_PASS,
        database=MYSQL_DB, charset="utf8mb4",
        connect_timeout=3
    )

def query_latest():
    try:
        db = get_db()
        cur = db.cursor(pymysql.cursors.DictCursor)
        cur.execute("SELECT * FROM sensor_data ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
        cur.close()
        db.close()
        if row:
            # 清理bytes和datetime
            for k in list(row.keys()):
                v = row[k]
                if isinstance(v, bytes):
                    row[k] = v.decode("utf-8", errors="ignore")
                elif hasattr(v, "strftime"):
                    row[k] = v.strftime("%Y-%m-%d %H:%M:%S")
            # 字段映射: elderly_guardian → 标准名称
            if "timestamp" in row and "created_at" not in row:
                row["created_at"] = row.pop("timestamp")
            if "heart_rate" in row and "max_hr" not in row:
                row["max_hr"] = row["heart_rate"]
                row["max_hr_v"] = 1 if row["heart_rate"] > 0 else 0
            if "temperature" in row and "dht_temp" not in row:
                row["dht_temp"] = row["temperature"]
            if "fall_alert" in row and "sw420" not in row:
                row["sw420"] = row["fall_alert"]
            return row
    except Exception as e:
        log(f"query_latest error: {e}")
    return None

def check_alarms(data):
    alarms = []
    if not data:
        return alarms
    if data.get("mq2_alarm") == 1:
        alarms.append({"type": "gas", "level": "danger", "msg": "可燃气体/烟雾报警！"})
    if data.get("sw420") == 1:
        alarms.append({"type": "fall", "level": "danger", "msg": "检测到异常震动/可能摔倒！"})
    hr = data.get("max_hr")
    hr_valid = data.get("max_hr_v")
    if hr is not None and hr_valid == 1:
        if hr < ALARM_CONFIG["heart_rate_min"]:
            alarms.append({"type": "hr_low", "level": "danger", "msg": f"心率过低: {hr} bpm"})
        elif hr > ALARM_CONFIG["heart_rate_max"]:
            alarms.append({"type": "hr_high", "level": "warning", "msg": f"心率过高: {hr} bpm"})
    spo2 = data.get("max_spo2")
    spo2_valid = data.get("max_spo2_v")
    if spo2 is not None and spo2_valid == 1:
        if spo2 < ALARM_CONFIG["spo2_min"]:
            alarms.append({"type": "spo2_low", "level": "danger", "msg": f"血氧过低: {spo2}%"})
    temp = data.get("dht_temp")
    if temp is not None:
        if temp < ALARM_CONFIG["temp_min"] or temp > ALARM_CONFIG["temp_max"]:
            alarms.append({"type": "temp", "level": "warning", "msg": f"环境温度异常: {temp}°C"})
    return alarms

# ========== 摄像头管理 ==========
def start_camera():
    global camera_running, camera_process
    if not ENABLE_CAMERA:
        log("Camera: DISABLED (ENABLE_CAMERA=False)")
        return False
    if camera_running:
        return True

    # 如果摄像头被 ElderGuard 占用，等待几秒后重试
    max_retries = 10
    for attempt in range(max_retries):
        # 尝试使用 ffmpeg 流模式，写入独立文件（不覆盖 QT 的 snap）
        try:
            cmd = [
                "ffmpeg", "-loglevel", "error",
                "-f", "v4l2",
                "-video_size", CAMERA_RES,
                "-i", CAMERA_DEV,
                "-vf", "fps=" + str(CAMERA_FPS),
                "-q:v", str(CAMERA_QUALITY),
                "-update", "1",
                "-y", CAMERA_SNAP_MOBILE
            ]
            camera_process = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(2.5)
            if camera_process.poll() is not None:
                # ffmpeg 进程已退出，可能摄像头被占用
                log(f"Camera: attempt {attempt+1}/{max_retries}, device busy, retrying...")
                camera_process = None
                time.sleep(3)
                continue
            if os.path.exists(CAMERA_SNAP_MOBILE) and os.path.getsize(CAMERA_SNAP_MOBILE) > 100:
                camera_running = True
                log("Camera: mobile stream mode OK → " + CAMERA_SNAP_MOBILE)
                return True
            else:
                log(f"Camera: waiting for first frame... attempt {attempt+1}")
                time.sleep(2)
                if os.path.exists(CAMERA_SNAP_MOBILE) and os.path.getsize(CAMERA_SNAP_MOBILE) > 100:
                    camera_running = True
                    log("Camera: mobile stream mode OK (delayed)")
                    return True
        except Exception as e:
            log(f"Camera stream init error: {e}")
            if camera_process:
                try: camera_process.terminate()
                except: pass
                camera_process = None
            time.sleep(3)

    # 如果 ffmpeg 流模式完全失败，回退到单帧 loop 模式
    log("Camera: stream mode failed after retries, trying snap loop...")
    if camera_process:
        try: camera_process.terminate()
        except: pass
        camera_process = None

    try:
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-f", "v4l2", "-i", CAMERA_DEV,
             "-vframes", "1", "-q:v", str(CAMERA_QUALITY), "-y", CAMERA_SNAP_MOBILE],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5
        )
        if os.path.exists(CAMERA_SNAP_MOBILE) and os.path.getsize(CAMERA_SNAP_MOBILE) > 100:
            camera_running = True
            threading.Thread(target=camera_snap_loop, daemon=True).start()
            log("Camera: snap loop mode OK → " + CAMERA_SNAP_MOBILE)
            return True
    except Exception as e:
        log(f"Camera snap error: {e}")

    return False

def stop_camera():
    global camera_running, camera_process
    if camera_process:
        try:
            camera_process.terminate()
            camera_process.wait(timeout=3)
        except:
            try:
                camera_process.kill()
            except:
                pass
        camera_process = None
    camera_running = False
    # Clean up snapshots
    for snap in [CAMERA_SNAP_MOBILE, CAMERA_SNAP]:
        try:
            if os.path.exists(snap):
                os.remove(snap)
        except:
            pass
    log("Camera stopped")

def camera_keepalive():
    """后台线程: 维持摄像头抓帧进程"""
    if not ENABLE_CAMERA:
        return
    global camera_running, camera_process
    while True:
        time.sleep(5)
        if not camera_running:
            continue
        if camera_process is None or camera_process.poll() is not None:
            log("Camera process died, restarting...")
            camera_running = False
            start_camera()

def camera_snap_loop():
    """备用: 单帧loop模式 (ffmpeg streaming不可用时)"""
    if not ENABLE_CAMERA:
        return
    global camera_running
    while True:
        if camera_running and (camera_process is None or camera_process.poll() is not None):
            try:
                subprocess.run(
                    ["ffmpeg", "-loglevel", "error", "-f", "v4l2", "-i", CAMERA_DEV,
                     "-vframes", "1", "-q:v", str(CAMERA_QUALITY), "-y", CAMERA_SNAP_MOBILE],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5
                )
            except:
                pass
        time.sleep(1.0 / CAMERA_FPS)

# ========== HTML 页面 ==========
HTML_PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<title>ElderGuard 老人守护</title>
<style>
* { margin:0; padding:0; box-sizing:border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  background: #0a0f18; color: #e0e6f0; min-height: 100vh;
  transition: background 0.5s;
}
body.alarm-active {
  animation: alarmFlash 0.5s infinite alternate;
}
@keyframes alarmFlash {
  from { background: #1a0000; }
  to   { background: #3a0000; }
}
.container { max-width: 480px; margin: 0 auto; padding: 12px 14px; }

/* 顶部状态栏 */
.status-bar {
  display: flex; align-items: center; justify-content: space-between;
  padding: 8px 0; border-bottom: 1px solid #1e2a3a; margin-bottom: 12px;
}
.status-bar .title { font-size: 20px; font-weight: 700; color: #4fc3f7; letter-spacing: 1px; }
.status-dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; margin-right: 6px; }
.status-dot.online { background: #4caf50; box-shadow: 0 0 8px #4caf50; }
.status-dot.offline { background: #f44336; }
.status-text { font-size: 13px; color: #78909c; }
.update-time { font-size: 12px; color: #546e7a; text-align: center; margin: 4px 0; }

/* 报警横幅 */
.alarm-banner {
  display: none;
  background: #d32f2f; color: #fff; border-radius: 12px;
  padding: 14px 16px; margin-bottom: 10px; font-size: 15px;
  animation: pulse 1s infinite; text-align: center; font-weight: 600;
}
.alarm-banner.show { display: block; }
.alarm-item { margin: 4px 0; }

@keyframes pulse {
  0%,100% { transform: scale(1); }
  50%     { transform: scale(1.02); }
}

/* ======== 紧急呼叫按钮区 ======== */
.emergency-bar {
  display: grid; grid-template-columns: 1fr 1fr; gap: 8px;
  margin-bottom: 10px;
}
.call-btn {
  display: flex; align-items: center; justify-content: center;
  gap: 8px; padding: 14px 10px; border-radius: 14px; border: none;
  font-size: 16px; font-weight: 700; color: #fff; cursor: pointer;
  transition: all 0.2s; text-decoration: none; letter-spacing: 1px;
}
.call-btn:active { transform: scale(0.95); opacity: 0.85; }
.call-btn-emergency {
  background: linear-gradient(135deg, #d32f2f, #b71c1c);
  box-shadow: 0 4px 16px rgba(211,47,47,0.4);
}
.call-btn-family {
  background: linear-gradient(135deg, #1565c0, #0d47a1);
  box-shadow: 0 4px 16px rgba(21,101,192,0.4);
}
.call-btn .phone-icon { font-size: 22px; }
.call-btn .phone-label { font-size: 13px; opacity: 0.85; margin-top: 2px; }

/* ======== 监控画面区 ======== */
.camera-section {
  background: #111922; border-radius: 14px; border: 1px solid #1e2d40;
  margin-bottom: 10px; overflow: hidden;
}
.camera-header {
  display: flex; align-items: center; justify-content: space-between;
  padding: 10px 14px; background: #151e2b; border-bottom: 1px solid #1e2d40;
}
.camera-header .label {
  font-size: 14px; font-weight: 600; color: #90a4ae;
  display: flex; align-items: center; gap: 6px;
}
.camera-header .live-dot {
  width: 8px; height: 8px; border-radius: 50%;
  background: #f44336; animation: livePulse 1.5s infinite;
  display: inline-block;
}
@keyframes livePulse {
  0%,100% { opacity: 1; }
  50% { opacity: 0.4; }
}
.camera-fps { font-size: 11px; color: #4caf50; margin-left: 8px; }
.camera-status { font-size: 12px; color: #78909c; }
.camera-body {
  position: relative; background: #000;
  display: flex; align-items: center; justify-content: center;
  min-height: 200px;
}
.camera-body img {
  width: 100%; display: block; object-fit: contain;
  max-height: 300px; image-rendering: auto; 
}
.camera-placeholder {
  text-align: center; color: #546e7a; padding: 40px;
}
.camera-placeholder .icon { font-size: 48px; margin-bottom: 10px; }
.camera-placeholder .text { font-size: 14px; }

/* 传感器卡片 */
.card-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.card {
  background: #111922; border-radius: 14px; padding: 14px 10px;
  text-align: center; border: 1px solid #1e2d40;
  transition: border-color 0.3s, box-shadow 0.3s;
}
.card.alarm { border-color: #f44336; box-shadow: 0 0 16px rgba(244,67,54,0.3); }
.card .icon { font-size: 24px; margin-bottom: 4px; }
.card .label { font-size: 11px; color: #607d8b; margin-bottom: 2px; text-transform: uppercase; letter-spacing: 1px; }
.card .value { font-size: 26px; font-weight: 700; color: #e0e6f0; }
.card .unit  { font-size: 12px; color: #78909c; margin-left: 2px; }
.card .sub   { font-size: 11px; color: #546e7a; margin-top: 2px; }

/* 颜色编码 */
.val-ok     { color: #4caf50 !important; }
.val-warn   { color: #ff9800 !important; }
.val-danger { color: #f44336 !important; }

/* 全宽卡 */
.card-full { grid-column: 1 / -1; }

/* 设备信息 */
.info-row {
  display: flex; justify-content: space-between; align-items: center;
  padding: 8px 0; border-top: 1px solid #1e2a3a; margin-top: 10px;
  font-size: 11px; color: #546e7a;
}

/* 底部按钮 */
.btn-row { display: flex; gap: 6px; margin-top: 10px; }
.btn {
  flex: 1; padding: 12px; border-radius: 12px; border: none;
  font-size: 14px; font-weight: 600; cursor: pointer;
  color: #fff; text-align: center; transition: opacity 0.2s;
}
.btn:active { opacity: 0.7; }
.btn-test    { background: #e65100; }
.btn-silence { background: #2e7d32; }
.btn-silence.active { background: #c62828; }

.silence-hint {
  text-align: center; font-size: 11px; color: #ff9800;
  padding: 2px; display: none;
}
.silence-hint.show { display: block; }

/* 加载 */
.loading { text-align: center; padding: 60px 20px; color: #607d8b; }
.spinner {
  width: 40px; height: 40px; margin: 0 auto 16px;
  border: 3px solid #1e2d40; border-top-color: #4fc3f7;
  border-radius: 50%; animation: spin 0.8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }

/* ======== v3 自动拨号弹窗 ======== */
.auto-call-overlay {
  display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%;
  background: rgba(0,0,0,0.9); z-index: 9999;
  flex-direction: column; align-items: center; justify-content: center;
}
.auto-call-overlay.show { display: flex; }
.auto-call-dialog {
  background: linear-gradient(145deg, #1a1a2e, #16213e);
  border: 2px solid #d32f2f; border-radius: 20px;
  padding: 30px 24px; text-align: center; max-width: 360px; width: 90%;
  box-shadow: 0 0 40px rgba(211,47,47,0.4);
}
.auto-call-dialog .alert-icon { font-size: 64px; margin-bottom: 12px; }
.auto-call-dialog .alert-title { font-size: 22px; font-weight: 800; color: #ff5252; margin-bottom: 8px; }
.auto-call-dialog .alert-subtitle { font-size: 14px; color: #b0bec5; margin-bottom: 6px; }
.auto-call-dialog .alert-reason {
  font-size: 13px; color: #ffab40; margin-bottom: 16px;
  padding: 8px 12px; background: rgba(255,171,64,0.1);
  border-radius: 8px; border: 1px solid rgba(255,171,64,0.3);
}
.auto-call-dialog .countdown { font-size: 48px; font-weight: 900; color: #ff5252; margin: 12px 0; }
.auto-call-dialog .countdown-label { font-size: 13px; color: #78909c; margin-bottom: 16px; }
.auto-call-buttons { display: flex; gap: 10px; justify-content: center; }
.auto-call-buttons button { padding: 14px 24px; border: none; border-radius: 14px; font-size: 16px; font-weight: 700; cursor: pointer; color: #fff; }
.auto-call-buttons button:active { transform: scale(0.95); }
.btn-call-now { background: linear-gradient(135deg, #d32f2f, #b71c1c); box-shadow: 0 4px 16px rgba(211,47,47,0.4); flex: 2; }
.btn-call-cancel { background: #37474f; flex: 1; }

/* 响应式: 横屏时增大摄像头区域 */
@media (orientation: landscape) {
  .camera-body { min-height: 260px; }
  .camera-body img { max-height: 400px; }
}
</style>
</head>
<body>
<div class="container" id="app">

  <!-- 加载中 -->
  <div id="loading-box" class="loading">
    <div class="spinner"></div>
    <div>正在连接设备...</div>
  </div>

  <!-- 主面板 -->
  <div id="main-panel" style="display:none">

    <div class="status-bar">
      <div class="title">ElderGuard 守护</div>
      <div>
        <span class="status-dot online" id="status-dot"></span>
        <span class="status-text" id="status-label">在线</span>
      </div>
    </div>

    <!-- 报警横幅 -->
    <div id="alarm-banner" class="alarm-banner"></div>

    <!-- 按钮报警紧急提示 -->
    <div id="btn-alarm-banner" class="alarm-banner" style="display:none;background:#ff0000;animation:alarmFlash 0.3s infinite alternate">
      <div style="font-size:18px;font-weight:700">🚨 老人按下紧急按钮！</div>
      <div style="font-size:13px;margin-top:4px" id="btn-alarm-detail"></div>
      <div style="margin-top:8px">
        <button class="call-btn call-btn-emergency" onclick="triggerManualCall()" style="display:inline-block;padding:8px 16px;font-size:14px;border:none;cursor:pointer">
          🚨 立即拨打 """ + EMERGENCY_PHONE + r"""
        </button>
      </div>
    </div>

    <!-- ====== 一键拨号按钮 ====== -->
    <div class="emergency-bar">
      <button class="call-btn call-btn-emergency" onclick="triggerManualCall()" style="border:none;cursor:pointer;width:100%">
        <span class="phone-icon">🚨</span>
        <div>
          <div>紧急呼叫</div>
          <div class="phone-label">""" + EMERGENCY_PHONE + r"""</div>
        </div>
      </button>
      <button class="call-btn call-btn-family" onclick="triggerManualCall()" style="border:none;cursor:pointer;width:100%">
        <span class="phone-icon">📞</span>
        <div>
          <div>联系家人</div>
          <div class="phone-label">""" + EMERGENCY_PHONE + r"""</div>
        </div>
      </button>
    </div>

    <!-- ====== 实时监控画面 ====== -->
    <div class="camera-section">
      <div class="camera-header">
        <div class="label">
          <span class="live-dot"></span> 实时监控画面
          <span class="camera-fps" id="cam-fps"></span>
        </div>
        <div class="camera-status" id="cam-status">连接中...</div>
      </div>
      <div class="camera-body" id="camera-body">
        <div class="camera-placeholder" id="cam-placeholder">
          <div class="icon">📷</div>
          <div class="text">摄像头加载中...</div>
        </div>
        <img id="cam-img" src="" alt="监控画面" style="display:none" onload="onCamLoaded()" onerror="onCamError()">
      </div>
    </div>

    <div class="update-time" id="update-time">--</div>

    <!-- 传感器卡片 -->
    <div class="card-grid">
      <div class="card" id="card-hr">
        <div class="icon">❤️</div>
        <div class="label">心率</div>
        <div><span class="value" id="val-hr">--</span><span class="unit">bpm</span></div>
        <div class="sub" id="sub-hr"></div>
      </div>
      <div class="card" id="card-spo2">
        <div class="icon">🫁</div>
        <div class="label">血氧</div>
        <div><span class="value" id="val-spo2">--</span><span class="unit">%</span></div>
        <div class="sub" id="sub-spo2"></div>
      </div>
      <div class="card" id="card-temp">
        <div class="icon">🌡️</div>
        <div class="label">温度</div>
        <div><span class="value" id="val-temp">--</span><span class="unit">°C</span></div>
        <div class="sub" id="sub-temp"></div>
      </div>
      <div class="card" id="card-hum">
        <div class="icon">💧</div>
        <div class="label">湿度</div>
        <div><span class="value" id="val-hum">--</span><span class="unit">%</span></div>
        <div class="sub" id="sub-hum"></div>
      </div>
      <div class="card" id="card-gas">
        <div class="icon">🔥</div>
        <div class="label">燃气浓度</div>
        <div><span class="value" id="val-gas">--</span><span class="unit">V</span></div>
        <div class="sub" id="sub-gas"></div>
      </div>
      <div class="card" id="card-sw420">
        <div class="icon">📳</div>
        <div class="label">震动强度</div>
        <div><span class="value" id="val-sw420">--</span><span class="unit">%</span></div>
        <div class="sub" id="sub-sw420"></div>
      </div>
    </div>

    <!-- 融合评分全宽卡 -->
    <div class="card card-full" id="card-fusion" style="margin-top:8px">
      <div class="icon">🤖</div>
      <div class="label">AI融合检测 (YOLO + SW420)</div>
      <div style="display:flex;align-items:center;justify-content:center;gap:12px;margin-top:4px">
        <div style="text-align:center">
          <div style="font-size:11px;color:#607d8b">融合评分</div>
          <div style="font-size:28px;font-weight:700" id="val-fusion-score">--</div>
        </div>
        <div style="width:2px;height:36px;background:#1e2d40"></div>
        <div style="text-align:center">
          <div style="font-size:11px;color:#607d8b">YOLO</div>
          <div style="font-size:16px;font-weight:600" id="val-fusion-yolo">--</div>
        </div>
        <div style="width:2px;height:36px;background:#1e2d40"></div>
        <div style="text-align:center">
          <div style="font-size:11px;color:#607d8b">SW420</div>
          <div style="font-size:16px;font-weight:600" id="val-fusion-sw">--</div>
        </div>
        <div style="width:2px;height:36px;background:#1e2d40"></div>
        <div style="text-align:center">
          <div style="font-size:11px;color:#607d8b">状态</div>
          <div style="font-size:14px;font-weight:600" id="val-fusion-state">等待数据</div>
        </div>
      </div>
      <div class="sub" id="sub-fusion"></div>
    </div>

    <div class="btn-row">
      <button class="btn btn-test" onclick="sendTest()">发送测试报警</button>
      <button class="btn btn-silence" id="btn-silence" onclick="toggleSilence()">🔇 静音</button>
    </div>
    <div class="silence-hint" id="silence-hint">警报声音已关闭，仅保留画面闪烁和震动</div>

    <div class="info-row">
      <span>设备: 2K3000-001</span>
      <span id="data-count">--</span>
    </div>

  </div>
</div>

<!-- ====== v3 自动拨号弹窗 ====== -->
<div class="auto-call-overlay" id="auto-call-overlay">
  <div class="auto-call-dialog">
    <div class="alert-icon">🚨</div>
    <div class="alert-title">检测到紧急情况！</div>
    <div class="alert-subtitle" id="auto-call-subtitle">疑似老人摔倒或紧急求助</div>
    <div class="alert-reason" id="auto-call-reason"></div>
    <div class="countdown-label">将在以下时间自动拨打紧急联系人</div>
    <div class="countdown" id="auto-call-countdown">10</div>
    <div class="countdown-label">秒后自动拨打</div>
    <div class="auto-call-buttons">
      <button class="btn-call-now" onclick="callNow()">📞 立即拨打</button>
      <button class="btn-call-cancel" onclick="cancelAutoCall()">✕ 取消</button>
    </div>
  </div>
</div>

<script>
// ========== v3 自动拨号状态 ==========
var autoCallTimer = null;
var autoCallCountdown = 10;
var autoCallActive = false;
var lastAutoCallTime = 0;
var AUTO_CALL_DELAY = 10;        // 自动拨号倒计时(秒)
var AUTO_CALL_COOLDOWN = 60;     // 冷却时间(秒)

// 自动拨号功能：检测到摔倒或按钮报警时触发
function startAutoCall(reason) {
    var now = Date.now();
    // 冷却期内不重复触发
    if (now - lastAutoCallTime < AUTO_CALL_COOLDOWN * 1000) return;
    // 已激活则不重复
    if (autoCallActive) return;

    autoCallActive = true;
    autoCallCountdown = AUTO_CALL_DELAY;

    document.getElementById('auto-call-reason').textContent = reason || '检测到异常情况';
    document.getElementById('auto-call-subtitle').textContent = '疑似老人摔倒或紧急求助';
    document.getElementById('auto-call-overlay').classList.add('show');
    document.getElementById('auto-call-countdown').textContent = autoCallCountdown;

    // 触发警报
    initAudio(); playAlarmSound(); vibrate([500, 200, 500, 200, 500]);

    // 开始倒计时
    autoCallTimer = setInterval(function() {
        autoCallCountdown--;
        document.getElementById('auto-call-countdown').textContent = autoCallCountdown;
        if (autoCallCountdown <= 0) {
            clearInterval(autoCallTimer);
            executeCall();
        }
    }, 1000);
}

function executeCall() {
    lastAutoCallTime = Date.now();
    autoCallActive = false;
    document.getElementById('auto-call-overlay').classList.remove('show');
    // 使用 tel: 协议调用手机拨号
    window.location.href = 'tel:' + EMERGENCY_PHONE;
}

function callNow() {
    if (autoCallTimer) clearInterval(autoCallTimer);
    executeCall();
}

function cancelAutoCall() {
    if (autoCallTimer) clearInterval(autoCallTimer);
    autoCallActive = false;
    document.getElementById('auto-call-overlay').classList.remove('show');
    lastAutoCallTime = Date.now();
}

function triggerManualCall() {
    startAutoCall('手动紧急呼叫');
}

// ========== 全局状态 ==========
var isSilent = false;
var alarmSoundReady = false;
var audioCtx = null;
var camErrorCount = 0;
var camRefreshTimer = null;

// ========== 摄像头（自适应刷新，不卡顿）==========
var camLoadTimes = [];
var camLoadIndex = 0;
var camNextTimer = null;

function refreshCamera() {
    // 取消上一次还没触发的定时器，防止堆积
    if (camNextTimer) { clearTimeout(camNextTimer); camNextTimer = null; }
    var img = document.getElementById('cam-img');
    var t0 = performance.now();
    img.setAttribute('data-t0', t0);
    img.src = '/camera.jpg?t=' + Date.now();
}

function onCamLoaded() {
    var img = document.getElementById('cam-img');
    var t0 = parseFloat(img.getAttribute('data-t0') || '0');
    var loadMs = Math.round(performance.now() - t0);

    document.getElementById('cam-placeholder').style.display = 'none';
    img.style.display = 'block';
    document.getElementById('cam-status').textContent = '● 实时';
    document.getElementById('cam-status').style.color = '#4caf50';
    camErrorCount = 0;

    // 记录最近10次加载时间，计算实时FPS
    camLoadTimes.push({time: Date.now(), ms: loadMs});
    if (camLoadTimes.length > 10) camLoadTimes.shift();
    if (camLoadTimes.length >= 2) {
        var span = camLoadTimes[camLoadTimes.length-1].time - camLoadTimes[0].time;
        var fps = span > 0 ? Math.round((camLoadTimes.length-1) / (span/1000)) : 0;
        document.getElementById('cam-fps').textContent = fps + 'fps';
    }

    // 自适应：加载完后等 50ms 再请求下一帧，保证不堆积
    var delay = Math.max(50, 200 - loadMs); // 最快200ms一帧(5fps)
    camNextTimer = setTimeout(refreshCamera, delay);
}

function onCamError() {
    camErrorCount++;
    if (camErrorCount < 3) {
        camNextTimer = setTimeout(refreshCamera, 2000);
    } else {
        document.getElementById('cam-img').style.display = 'none';
        document.getElementById('cam-placeholder').style.display = 'block';
        var ph = document.getElementById('cam-placeholder');
        ph.querySelector('.icon').textContent = '⚠️';
        ph.querySelector('.text').textContent = '摄像头未连接或未就绪';
        document.getElementById('cam-status').textContent = '离线';
        document.getElementById('cam-status').style.color = '#f44336';
        document.getElementById('cam-fps').textContent = '';
    }
}

// ========== 音频 ==========
function initAudio() {
    if (audioCtx) return;
    try {
        audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        alarmSoundReady = true;
    } catch(e) {}
}

function playAlarmSound() {
    if (!alarmSoundReady || isSilent) return;
    try {
        var ctx = audioCtx, now = ctx.currentTime;
        var osc1 = ctx.createOscillator(), osc2 = ctx.createOscillator(), gain = ctx.createGain();
        osc1.type = 'square'; osc2.type = 'square';
        osc1.frequency.setValueAtTime(880, now);
        osc1.frequency.setValueAtTime(660, now + 0.15);
        osc1.frequency.setValueAtTime(880, now + 0.3);
        osc1.frequency.setValueAtTime(660, now + 0.45);
        osc2.frequency.setValueAtTime(660, now);
        osc2.frequency.setValueAtTime(880, now + 0.15);
        osc2.frequency.setValueAtTime(660, now + 0.3);
        osc2.frequency.setValueAtTime(880, now + 0.45);
        gain.gain.setValueAtTime(0.3, now);
        gain.gain.exponentialRampToValueAtTime(0.01, now + 0.6);
        osc1.connect(gain); osc2.connect(gain); gain.connect(ctx.destination);
        osc1.start(now); osc1.stop(now + 0.6);
        osc2.start(now); osc2.stop(now + 0.6);
    } catch(e) {}
}

function vibrate(pattern) {
    try { if (navigator.vibrate) navigator.vibrate(pattern); } catch(e) {}
}

// ========== 数据刷新 ==========
function fetchData() {
    fetch('/api/current')
        .then(function(r) { return r.json(); })
        .then(function(resp) {
            document.getElementById('loading-box').style.display = 'none';
            document.getElementById('main-panel').style.display = 'block';
            updateDisplay(resp.data);
            updateAlarms(resp.alarms || []);
            updateBtnAlarm(resp.btn_alarm || null);
            updateSW420(resp.sw420 || null);
            updateFusionDisplay(resp.fusion || null);
            updateTime(resp.data ? resp.data.created_at : null);
            updateDBInfo(resp.db_count || 0);
            document.getElementById('status-dot').className = 'status-dot online';
            document.getElementById('status-label').textContent = '在线';
        })
        .catch(function(err) {
            document.getElementById('status-dot').className = 'status-dot offline';
            document.getElementById('status-label').textContent = '离线';
        });
}

// ========== 按钮报警检测 ==========
var lastBtnAlarmId = null; // 避免重复触发

function updateBtnAlarm(alarm) {
    var banner = document.getElementById('btn-alarm-banner');
    if (!alarm || alarm.status === undefined) {
        banner.style.display = 'none';
        return;
    }
    // ESP32按钮: LOW(0)=按下=报警, HIGH(1)=松开
    var isPressed = (alarm.status == 0);
    if (!isPressed) {
        // 松开状态：隐藏横幅
        banner.style.display = 'none';
        lastBtnAlarmId = null;
        return;
    }
    // 按下状态：显示紧急报警
    var alarmKey = alarm.ts + '_' + alarm.received_at;
    if (lastBtnAlarmId !== alarmKey) {
        // 新的按下事件，触发报警
        lastBtnAlarmId = alarmKey;
        initAudio();
        playAlarmSound();
        vibrate([300, 100, 300, 100, 500]);
        // v3: 自动触发拨号
        startAutoCall('老人按下紧急按钮求助！');
    }

    banner.style.display = 'block';
    document.getElementById('btn-alarm-detail').textContent =
        '时间: ' + (alarm.received_at || '--') + ' | 状态: 按下报警中';

    // 同时让body闪烁
    document.body.className = 'alarm-active';
}

function updateDisplay(data) {
    if (!data) return;
    // 心率
    var hr = data.max_hr, hr_v = data.max_hr_v;
    var hrEl = document.getElementById('val-hr');
    var cardHr = document.getElementById('card-hr');
    if (hr !== null && hr_v == 1) {
        hrEl.textContent = hr;
        if (hr < 40 || hr > 130) { hrEl.className = 'value val-danger'; cardHr.className = 'card alarm'; }
        else if (hr > 110) { hrEl.className = 'value val-warn'; cardHr.className = 'card'; }
        else { hrEl.className = 'value val-ok'; cardHr.className = 'card'; }
        document.getElementById('sub-hr').textContent = '实时';
    } else {
        hrEl.textContent = '--'; hrEl.className = 'value'; cardHr.className = 'card';
        document.getElementById('sub-hr').textContent = '等待数据';
    }
    // 血氧
    var spo2 = data.max_spo2, spo2_v = data.max_spo2_v;
    var spo2El = document.getElementById('val-spo2');
    var cardSpo2 = document.getElementById('card-spo2');
    if (spo2 !== null && spo2_v == 1) {
        spo2El.textContent = spo2;
        if (spo2 < 90) { spo2El.className = 'value val-danger'; cardSpo2.className = 'card alarm'; }
        else { spo2El.className = 'value val-ok'; cardSpo2.className = 'card'; }
        document.getElementById('sub-spo2').textContent = '实时';
    } else {
        spo2El.textContent = '--'; spo2El.className = 'value'; cardSpo2.className = 'card';
        document.getElementById('sub-spo2').textContent = '等待数据';
    }
    // 温度
    var temp = data.dht_temp;
    document.getElementById('val-temp').textContent = temp !== null ? temp.toFixed(1) : '--';
    var cardTemp = document.getElementById('card-temp');
    if (temp !== null && (temp > 42 || temp < 35)) {
        document.getElementById('val-temp').className = 'value val-danger';
        cardTemp.className = 'card alarm';
    } else {
        document.getElementById('val-temp').className = 'value val-ok';
        cardTemp.className = 'card';
    }
    // 湿度
    var hum = data.dht_hum;
    document.getElementById('val-hum').textContent = hum !== null ? hum.toFixed(1) : '--';
    document.getElementById('val-hum').className = 'value val-ok';
    // 燃气
    var gas = data.mq2_v, gasAlarm = data.mq2_alarm;
    document.getElementById('val-gas').textContent = gas !== null ? gas.toFixed(2) : '--';
    var cardGas = document.getElementById('card-gas');
    if (gasAlarm == 1) {
        document.getElementById('val-gas').className = 'value val-danger';
        document.getElementById('sub-gas').textContent = '⚠ 报警中';
        cardGas.className = 'card alarm';
    } else {
        document.getElementById('val-gas').className = 'value val-ok';
        document.getElementById('sub-gas').textContent = gas !== null ? '正常' : '';
        cardGas.className = 'card';
    }
    // 震动强度
    var swIntensity = data.sw_intensity;
    var sw420El = document.getElementById('val-sw420');
    var cardSW420 = document.getElementById('card-sw420');
    if (swIntensity !== null && swIntensity !== undefined) {
        sw420El.textContent = swIntensity;
        document.getElementById('sub-sw420').textContent = '实时强度';
        if (swIntensity >= 30) {
            sw420El.className = 'value val-danger';
            cardSW420.className = 'card alarm';
        } else if (swIntensity >= 15) {
            sw420El.className = 'value val-warn';
            cardSW420.className = 'card';
        } else {
            sw420El.className = 'value val-ok';
            cardSW420.className = 'card';
        }
    } else {
        // fallback: use legacy sw420 boolean
        var sw = data.sw420;
        sw420El.textContent = sw == 1 ? '!!' : '0';
        document.getElementById('sub-sw420').textContent = sw == 1 ? '震动异常' : '正常';
        if (sw == 1) {
            sw420El.className = 'value val-danger';
            cardSW420.className = 'card alarm';
        } else {
            sw420El.className = 'value val-ok';
            cardSW420.className = 'card';
        }
    }
}

function updateAlarms(alarms) {
    var banner = document.getElementById('alarm-banner');
    var body = document.body;
    if (alarms.length > 0) {
        var msgs = alarms.map(function(a) { return '<div class="alarm-item">' + a.msg + '</div>'; }).join('');
        banner.innerHTML = '⚠ ' + msgs;
        banner.className = 'alarm-banner show';
        body.className = 'alarm-active';
        playAlarmSound();
        vibrate([500, 200, 500, 200, 500]);
    } else {
        banner.className = 'alarm-banner';
        banner.innerHTML = '';
        body.className = '';
    }
}

function updateTime(ts) { document.getElementById('update-time').textContent = '更新: ' + (ts || '--'); }
function updateDBInfo(count) { document.getElementById('data-count').textContent = '数据量: ' + count; }

// ========== SW420 强度 + 融合检测 ==========
function updateSW420(sw420) {
    // SW420 数据同时来自 /api/current (由 alarm_bridge POST updates)
    if (!sw420) return;
    var intensity = sw420.sw_intensity;
    var el = document.getElementById('val-sw420');
    var card = document.getElementById('card-sw420');
    el.textContent = intensity;
    if (intensity >= 30) {
        el.className = 'value val-danger';
        card.className = 'card alarm';
        document.getElementById('sub-sw420').textContent = '强烈震动！';
    } else if (intensity >= 15) {
        el.className = 'value val-warn';
        card.className = 'card';
        document.getElementById('sub-sw420').textContent = '轻微震动';
    } else {
        el.className = 'value val-ok';
        card.className = 'card';
        document.getElementById('sub-sw420').textContent = '平静';
    }
}

function updateFusionDisplay(fusion) {
    if (!fusion) return;

    var score = fusion.fusion_score;
    var elScore = document.getElementById('val-fusion-score');
    var cardFusion = document.getElementById('card-fusion');

    elScore.textContent = score + '%';

    // 颜色编码
    if (score >= 60) {
        elScore.className = 'val-danger';
        cardFusion.className = 'card card-full alarm';
        document.getElementById('sub-fusion').textContent = '🚨 融合报警: 疑似摔倒!';
        document.getElementById('val-fusion-state').textContent = '⚠ 报警';
        document.getElementById('val-fusion-state').className = 'val-danger';
    } else if (score >= 40) {
        elScore.className = 'val-warn';
        cardFusion.className = 'card card-full';
        document.getElementById('sub-fusion').textContent = '⚠ 注意: 评分偏高';
        document.getElementById('val-fusion-state').textContent = '关注';
        document.getElementById('val-fusion-state').className = 'val-warn';
    } else {
        elScore.className = 'val-ok';
        cardFusion.className = 'card card-full';
        document.getElementById('sub-fusion').textContent = '正常监测中';
        document.getElementById('val-fusion-state').textContent = '安全';
        document.getElementById('val-fusion-state').className = 'val-ok';
    }

    // 各分量显示
    document.getElementById('val-fusion-yolo').textContent =
        fusion.yolo_person ? (fusion.yolo_fall_score + '%') : '无人';
    document.getElementById('val-fusion-sw').textContent =
        (fusion.sw_intensity || 0) + '%-' + (fusion.sw_score || 0) + '%';

    // 动态权重提示
    if (fusion.person_lost) {
        document.getElementById('sub-fusion').textContent += ' | SW420权重80% (YOLO未检测到人)';
    } else {
        document.getElementById('sub-fusion').textContent += ' | 权重50%/50%';
    }
}

function fetchFusionStatus() {
    fetch('/api/fusion/status')
        .then(function(r) { return r.json(); })
        .then(function(resp) {
            // fusion_detail 来自 fusion_detector.py 写入的文件
            if (resp.fusion_detail) {
                var fd = resp.fusion_detail;
                // 构造兼容 fusion 格式
                var fusion = {
                    fusion_score: fd.fusion_score || 0,
                    yolo_person: fd.yolo ? fd.yolo.person_detected : false,
                    yolo_fall_score: fd.yolo ? fd.yolo.fall_score : 0,
                    sw_intensity: fd.sw420 ? fd.sw420.intensity : 0,
                    sw_score: fd.sw420 ? fd.sw420.mapped_score : 0,
                    person_lost: fd.state === 'person_lost'
                };
                updateFusionDisplay(fusion);
            } else if (resp.fusion) {
                updateFusionDisplay(resp.fusion);
            }
            // 同时更新 SW420
            if (resp.sw420) {
                updateSW420(resp.sw420);
            }
            // 更新融合报警横幅
            if (resp.fusion && resp.fusion.fusion_score >= 60) {
                updateFusionAlarm(resp.fusion);
            }
        })
        .catch(function(err) {});
}

var lastFusionAlarmScore = 0;
function updateFusionAlarm(fusion) {
    if (fusion.fusion_score === lastFusionAlarmScore) return;
    lastFusionAlarmScore = fusion.fusion_score;
    if (fusion.fusion_score >= 60) {
        initAudio();
        playAlarmSound();
        vibrate([200, 100, 200, 100, 400]);
        // v3: AI 融合检测到摔倒，自动触发拨号
        startAutoCall('AI融合检测到疑似摔倒！评分: ' + fusion.fusion_score + '%');
    }
}

function toggleSilence() {
    isSilent = !isSilent;
    var btn = document.getElementById('btn-silence');
    var hint = document.getElementById('silence-hint');
    if (isSilent) {
        btn.textContent = '🔊 解除静音';
        btn.className = 'btn btn-silence active';
        hint.className = 'silence-hint show';
    } else {
        btn.textContent = '🔇 静音';
        btn.className = 'btn btn-silence';
        hint.className = 'silence-hint';
    }
}

function sendTest() {
    if (!alarmSoundReady) initAudio();
    updateAlarms([{ type: 'test', level: 'warning', msg: '[测试报警] 这是一条测试报警消息' }]);
    vibrate([300, 100, 300, 100, 300]);
}

function fetchBtnAlarm() {
    fetch('/api/alarms/latest')
        .then(function(r) { return r.json(); })
        .then(function(resp) {
            if (resp.btn_alarm) {
                updateBtnAlarm(resp.btn_alarm);
            }
        })
        .catch(function(err) {});
}

// ========== 启动 ==========
document.addEventListener('click', function() { initAudio(); }, { once: true });
document.addEventListener('touchstart', function() { initAudio(); }, { once: true });

// 首次加载
fetchData();
refreshCamera();

// 传感器数据每3秒刷新，摄像头自适应刷新（由 onCamLoaded 驱动）
setInterval(fetchData, 3000);
// 按钮报警每1秒轮询（更及时）
setInterval(fetchBtnAlarm, 1000);
// 融合检测每2秒轮询（fusion_detector 每秒更新）
setInterval(fetchFusionStatus, 2000);
// 摄像头不再用固定定时器，改为 onCamLoaded 触发自适应刷新
</script>
</body>
</html>"""

# ========== HTTP Handler ==========
class DashboardHandler(BaseHTTPRequestHandler):
    def _send_html(self, code, html):
        body = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, content_type="image/jpeg"):
        if not os.path.exists(path):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not found")
            return
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self._send_html(200, HTML_PAGE)

        elif path == "/camera.jpg":
            # 双通道策略：
            # 1. 优先使用 mobile_dashboard 自己的 ffmpeg 快照
            # 2. 回退到 QT ElderGuard 写入的快照
            # 3. 都不存在则返回 503
            snap_to_use = None
            if os.path.exists(CAMERA_SNAP_MOBILE) and os.path.getsize(CAMERA_SNAP_MOBILE) > 100:
                snap_to_use = CAMERA_SNAP_MOBILE
            elif os.path.exists(CAMERA_SNAP) and os.path.getsize(CAMERA_SNAP) > 100:
                snap_to_use = CAMERA_SNAP

            if snap_to_use:
                self._send_file(snap_to_use, "image/jpeg")
            else:
                self.send_error(503, "Camera not ready")
            return  # 避免后续 fall into 404

        elif path == "/api/current":
            data = query_latest()
            alarms = check_alarms(data)
            try:
                db = get_db()
                cur = db.cursor()
                cur.execute("SELECT COUNT(*) FROM sensor_data")
                count = cur.fetchone()[0]
                cur.close()
                db.close()
            except:
                count = 0
            self._send_json(200, {
                "success": True,
                "data": data,
                "alarms": alarms,
                "btn_alarm": latest_btn_alarm,
                "sw420": latest_sw420,
                "fusion": latest_fusion,
                "db_count": count,
                "alarm_config": ALARM_CONFIG,
                "camera_active": camera_running,
                "emergency_phone": EMERGENCY_PHONE,
            })

        elif path == "/api/camera/status":
            # 检查两个 snap 文件
            mobile_ok = os.path.exists(CAMERA_SNAP_MOBILE) and os.path.getsize(CAMERA_SNAP_MOBILE) > 100
            qt_ok = os.path.exists(CAMERA_SNAP) and os.path.getsize(CAMERA_SNAP) > 100
            self._send_json(200, {
                "active": camera_running,
                "source": "mobile" if mobile_ok else ("qt" if qt_ok else "none"),
                "snap_exists": mobile_ok or qt_ok,
                "snap_size": max(
                    os.path.getsize(CAMERA_SNAP_MOBILE) if mobile_ok else 0,
                    os.path.getsize(CAMERA_SNAP) if qt_ok else 0
                ),
                "mobile_snap": CAMERA_SNAP_MOBILE,
                "mobile_ok": mobile_ok,
                "qt_snap": CAMERA_SNAP,
                "qt_ok": qt_ok,
            })

        elif path == "/api/alarms/latest":
            # 返回最近的按钮报警事件
            result = {"success": True, "btn_alarm": latest_btn_alarm}
            # 同时查一下数据库中最新的报警
            try:
                db = get_db()
                cur = db.cursor(pymysql.cursors.DictCursor)
                cur.execute(
                    "SELECT * FROM alarm_events ORDER BY id DESC LIMIT 5"
                )
                rows = cur.fetchall()
                cur.close()
                db.close()
                for r in rows:
                    if hasattr(r.get("created_at"), "strftime"):
                        r["created_at"] = r["created_at"].strftime("%Y-%m-%d %H:%M:%S")
                result["recent_alarms"] = rows
            except Exception as e:
                log(f"alarms/latest DB error: {e}")
                result["recent_alarms"] = []
            self._send_json(200, result)

        elif path == "/api/fusion/status":
            # 返回融合检测引擎的实时状态 (从文件读取)
            result = {
                "success": True,
                "sw420": latest_sw420,
                "fusion": latest_fusion,
            }
            # 尝试读取 fusion_detector 写入的状态文件
            try:
                if os.path.exists(fusion_status_file):
                    with open(fusion_status_file, "r") as f:
                        result["fusion_detail"] = json.load(f)
            except:
                pass
            self._send_json(200, result)

        else:
            self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/alarm":
            # 接收来自 alarm_bridge 的按钮报警通知
            content_len = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_len) if content_len > 0 else b"{}"
            try:
                data = json.loads(body)
                global latest_btn_alarm
                latest_btn_alarm = {
                    "source": data.get("source", "esp32_button"),
                    "type": data.get("type", "btn_press"),
                    "status": data.get("status", 0),
                    "status_name": "按下(报警)" if data.get("status") == 0 else "松开",
                    "ts": data.get("ts", 0),
                    "received_at": time.strftime("%Y-%m-%d %H:%M:%S")
                }
                log(f"BTN_ALARM received: {latest_btn_alarm}")
                self._send_json(200, {"success": True, "msg": "alarm recorded"})
            except Exception as e:
                log(f"POST /api/alarm error: {e}")
                self._send_json(400, {"success": False, "error": str(e)})

        elif path == "/api/sw420":
            # 接收 SW420 震动强度数据
            content_len = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_len) if content_len > 0 else b"{}"
            try:
                data = json.loads(body)
                global latest_sw420
                latest_sw420 = {
                    "sw_intensity": data.get("sw_intensity", 0),
                    "ts": data.get("ts", 0),
                    "received_at": time.strftime("%Y-%m-%d %H:%M:%S")
                }
                self._send_json(200, {"success": True})
            except Exception as e:
                self._send_json(400, {"success": False, "error": str(e)})

        elif path == "/api/fusion":
            # 接收融合检测报警
            content_len = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_len) if content_len > 0 else b"{}"
            try:
                data = json.loads(body)
                global latest_fusion
                latest_fusion = {
                    "fusion_score": data.get("fusion_score", 0),
                    "yolo_weight": data.get("yolo_weight", 50),
                    "sw_weight": data.get("sw_weight", 50),
                    "yolo_person": data.get("yolo_person", False),
                    "yolo_fall_score": data.get("yolo_fall_score", 0),
                    "sw_intensity": data.get("sw_intensity", 0),
                    "sw_score": data.get("sw_score", 0),
                    "person_lost": data.get("person_lost", False),
                    "ts": data.get("ts", 0),
                    "received_at": time.strftime("%Y-%m-%d %H:%M:%S")
                }
                log(f"FUSION_ALARM received: score={latest_fusion['fusion_score']}%")
                self._send_json(200, {"success": True})
            except Exception as e:
                log(f"POST /api/fusion error: {e}")
                self._send_json(400, {"success": False, "error": str(e)})
        else:
            self._send_json(405, {"error": "Method not allowed"})

    def log_message(self, format, *args):
        pass  # suppress default logs


def main():
    log(f"ElderGuard Mobile Dashboard v3 starting on port {PORT}")
    log(f"MySQL: {MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DB}")
    log(f"Camera: {CAMERA_DEV}")
    log(f"Emergency Phone: {EMERGENCY_PHONE}")
    log(f"Phone URL: http://192.168.1.103:{PORT}")

    # 摄像头在后台线程中初始化（不阻塞 HTTP 服务启动）
    # QT 的 camera_snap.jpg 作为回退，所以 HTTP 服务可以先跑起来
    def camera_init_async():
        log("Camera: background init starting...")
        if start_camera():
            log("Camera: initialized successfully (background)")
        else:
            log("Camera: WARNING - not available, using QT snap as fallback")

    threading.Thread(target=camera_init_async, daemon=True).start()
    # Camera keepalive thread
    threading.Thread(target=camera_keepalive, daemon=True).start()

    server = HTTPServer(("0.0.0.0", PORT), DashboardHandler)
    log(f"Server listening on 0.0.0.0:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("Server stopped")
        stop_camera()
        server.server_close()


if __name__ == "__main__":
    main()