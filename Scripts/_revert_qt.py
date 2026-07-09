# -*- coding: utf-8 -*-
"""
撤销 _apply.py 对 QT ElderGuard 源码的修改，恢复原始 videowidget
"""
import paramiko, sys, io, base64

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
HOST = '192.168.1.103'
USER = 'loongson'
PASS = 'loongson'

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, port=22, username=USER, password=PASS, timeout=15, banner_timeout=15, auth_timeout=15)

# ============================================================
# Step 1: 恢复 videowidget.h - 删除 m_snapCounter
# ============================================================
print("=== Step 1: 恢复 videowidget.h ===")
# 删除包含 m_snapCounter 的行
_, out, _ = ssh.exec_command("sed -i '/m_snapCounter/d' /home/loongson/ElderGuard/src/videowidget.h")
print(out.read().decode('utf-8', errors='replace'))

# 验证
_, out, _ = ssh.exec_command('grep -n "m_snapCounter\|m_frameSkip" /home/loongson/ElderGuard/src/videowidget.h')
print("验证 .h: " + out.read().decode('utf-8', errors='replace'))

# ============================================================
# Step 2: 恢复 videowidget.cpp - 删除 snap 写入代码块
# ============================================================
print("\n=== Step 2: 恢复 videowidget.cpp ===")

# 先检查当前内容
_, out, _ = ssh.exec_command("grep -n 'm_snapCounter' /home/loongson/ElderGuard/src/videowidget.cpp")
current = out.read().decode('utf-8', errors='replace')
print("当前 m_snapCounter 引用: " + current)

revert_script = """
import re

with open('/home/loongson/ElderGuard/src/videowidget.cpp', 'r') as f:
    content = f.read()

# 需要删除的 snap 代码块（含前后空行）
old_snap_block = '''
    m_snapCounter++;
    if (m_snapCounter >= 3) {
        m_snapCounter = 0;
        cv::Mat snap;
        cv::resize(frame, snap, cv::Size(320, 240));
        std::vector<uchar> buf;
        cv::imencode(".jpg", snap, buf, {cv::IMWRITE_JPEG_QUALITY, 50});
        if (!buf.empty()) {
            // 原子写入：先写临时文件，再 rename
            FILE* f = fopen("/tmp/camera_snap.tmp", "wb");
            if (f) {
                fwrite(buf.data(), 1, buf.size(), f);
                fclose(f);
                rename("/tmp/camera_snap.tmp", "/tmp/camera_snap.jpg");
            }
        }
    }

    if (!m_modelLoaded || !m_detector || !m_detector->isLoaded()) {'''

# 替换为空（恢复原始代码）
target = '''

    if (!m_modelLoaded || !m_detector || !m_detector->isLoaded()) {'''

if old_snap_block in content:
    content = content.replace(old_snap_block, target)
    with open('/home/loongson/ElderGuard/src/videowidget.cpp', 'w') as f:
        f.write(content)
    print("REVERT_OK")
else:
    # 可能已经有不同的空白，尝试宽松匹配
    # 用正则删除 m_snapCounter 相关代码块
    pattern = r'\n\s*m_snapCounter\+\+;.*?rename\("/tmp/camera_snap\.tmp", "/tmp/camera_snap\.jpg"\);\s*\}\s*\}[^}]*?\n'
    match = re.search(pattern, content, re.DOTALL)
    if match:
        content = content.replace(match.group(0), '\n')
        with open('/home/loongson/ElderGuard/src/videowidget.cpp', 'w') as f:
            f.write(content)
        print("REVERT_OK (regex)")
    else:
        print("PATTERN_NOT_FOUND")
        print("Content sample around emit frameCaptured:")
        idx = content.find('emit frameCaptured')
        if idx >= 0:
            print(content[idx:idx+600])
"""

script_b64 = base64.b64encode(revert_script.encode()).decode()
cmd = f'echo {script_b64} | base64 -d | python3'
_, out, _ = ssh.exec_command(cmd)
print(out.read().decode('utf-8', errors='replace'))

# 验证恢复结果
print("\n=== 验证恢复结果 ===")
_, out, _ = ssh.exec_command("grep -n 'm_snapCounter' /home/loongson/ElderGuard/src/videowidget.cpp")
verify = out.read().decode('utf-8', errors='replace')
if verify.strip():
    print("警告: m_snapCounter 仍然存在于 videowidget.cpp!")
    print(verify)
else:
    print("OK: videowidget.cpp 中已无 m_snapCounter")

_, out, _ = ssh.exec_command("grep -n 'm_snapCounter' /home/loongson/ElderGuard/src/videowidget.h")
verify_h = out.read().decode('utf-8', errors='replace')
if verify_h.strip():
    print("警告: m_snapCounter 仍然存在于 videowidget.h!")
else:
    print("OK: videowidget.h 中已无 m_snapCounter")

ssh.close()
print("\n恢复完成！下一步运行 _build.py 重新编译 ElderGuard。")
