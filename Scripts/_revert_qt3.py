# -*- coding: utf-8 -*-
"""彻底修复 videowidget.cpp，恢复原始代码"""
import paramiko, sys, io, base64

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
HOST = '192.168.1.103'
USER = 'loongson'
PASS = 'loongson'

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, port=22, username=USER, password=PASS, timeout=15)

# 先看完整的受影响区域
_, out, _ = ssh.exec_command("sed -n '260,300p' /home/loongson/ElderGuard/src/videowidget.cpp")
print("=== 当前代码 (260-300) ===")
content = out.read().decode('utf-8', errors='replace')
print(content)

# 精确修复：删除从 emit frameCaptured 后面到 if (!m_modelLoaded 之间的所有垃圾代码
fix_script = r"""
with open('/home/loongson/ElderGuard/src/videowidget.cpp', 'r') as f:
    content = f.read()

# 目标：emit frameCaptured(rawImg); 后紧跟空行 + if (!m_modelLoaded
# 当前垃圾：emit frameCaptured(rawImg);\n\n        cv::resize(frame, snap, ...) ... fclose(f);\n            }\n        }\n    }\n\n    if (!m_modelLoaded

# 用正则匹配并替换整个垃圾块
import re

# 匹配 emit frameCaptured(rawImg); 之后一直到 if (!m_modelLoaded 之前的所有垃圾代码
pattern = r'(emit frameCaptured\(rawImg\);\s*\n)\s*(.*?)(\n\s*if\s*\(\s*!\s*m_modelLoaded)'
match = re.search(pattern, content, re.DOTALL)
if match:
    replacement = match.group(1) + '\n' + match.group(3)
    content = content[:match.start()] + replacement + content[match.end():]
    with open('/home/loongson/ElderGuard/src/videowidget.cpp', 'w') as f:
        f.write(content)
    print("FIX_OK: garbage removed")
else:
    print("FIX_FAIL: pattern not found")
    # 打印 emit frameCaptured 附近内容
    idx = content.find('emit frameCaptured(rawImg)')
    if idx >= 0:
        print(content[idx:idx+400])
"""

script_b64 = base64.b64encode(fix_script.encode()).decode()
cmd = f'echo {script_b64} | base64 -d | python3'
_, out, _ = ssh.exec_command(cmd)
print("\n=== 修复结果 ===")
print(out.read().decode('utf-8', errors='replace'))

# 最终验证
_, out, _ = ssh.exec_command("sed -n '265,285p' /home/loongson/ElderGuard/src/videowidget.cpp")
print("=== 最终代码 ===")
print(out.read().decode('utf-8', errors='replace'))

# 检查是否还有残留
_, out, _ = ssh.exec_command("grep -n 'm_snapCounter\|cv::resize(frame, snap)\|camera_snap' /home/loongson/ElderGuard/src/videowidget.cpp")
residual = out.read().decode('utf-8', errors='replace')
if residual.strip():
    print("=== 警告: 仍有残留 ===")
    print(residual)
else:
    print("=== 完全干净，无残留 ===")

ssh.close()
