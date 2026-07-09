import paramiko, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
HOST, USER, PASS = '192.168.1.103', 'loongson', 'loongson'
ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, port=22, username=USER, password=PASS, timeout=30, banner_timeout=30, auth_timeout=30)

# 读取 videowidget.cpp 中的 onVideoFrameProbed 函数
_, out, _ = ssh.exec_command("grep -n '' /home/loongson/Desktop/ElderGuard_src/src/videowidget.cpp | grep -A50 'void VideoWidget::onVideoFrameProbed'")
print("=== onVideoFrameProbed ===")
print(out.read().decode('utf-8', errors='replace'))

# 读取 startCamera 函数
_, out, _ = ssh.exec_command("grep -n '' /home/loongson/Desktop/ElderGuard_src/src/videowidget.cpp | grep -A30 'void VideoWidget::startCamera'")
print("=== startCamera ===")
print(out.read().decode('utf-8', errors='replace'))

# 读取 videowidget.h
_, out, _ = ssh.exec_command('cat /home/loongson/Desktop/ElderGuard_src/src/videowidget.h')
print("=== videowidget.h ===")
print(out.read().decode('utf-8', errors='replace'))

# 检查QT版本
_, out, _ = ssh.exec_command('qmake --version 2>/dev/null || qmake-qt5 --version 2>/dev/null || pkg-config --modversion Qt5Core 2>/dev/null')
print("=== Qt Version ===")
print(out.read().decode('utf-8', errors='replace'))

# 检查OpenCV是否可用
_, out, _ = ssh.exec_command('pkg-config --modversion opencv4 2>/dev/null || pkg-config --modversion opencv 2>/dev/null')
print("=== OpenCV Version ===")
print(out.read().decode('utf-8', errors='replace'))

# 检查ElderGuard.pro 看是否链接了OpenCV
_, out, _ = ssh.exec_command('cat /home/loongson/Desktop/ElderGuard_src/ElderGuard.pro')
print("=== ElderGuard.pro ===")
print(out.read().decode('utf-8', errors='replace'))

ssh.close()
