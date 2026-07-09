# -*- coding: utf-8 -*-
"""直接删除 videowidget.cpp 中 m_snapCounter 相关代码块"""
import paramiko, sys, io, base64

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
HOST = '192.168.1.103'
USER = 'loongson'
PASS = 'loongson'

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, port=22, username=USER, password=PASS, timeout=15)

# 先看看具体代码上下文
_, out, _ = ssh.exec_command("sed -n '268,290p' /home/loongson/ElderGuard/src/videowidget.cpp")
print("=== 当前代码 (268-290) ===")
print(out.read().decode('utf-8', errors='replace'))

# 精确删除脚本：用行号定位删除
revert_script = """
with open('/home/loongson/ElderGuard/src/videowidget.cpp', 'r') as f:
    lines = f.readlines()

# 找到包含 m_snapCounter 的行并删除整个代码块
# 从 emit frameCaptured(rawImg); 之后的空行开始
# 删除到 if (!m_modelLoaded 之前的空行

new_lines = []
skip_mode = False
brace_depth = 0
in_snap_block = False

for i, line in enumerate(lines):
    stripped = line.strip()
    
    if 'm_snapCounter' in stripped:
        in_snap_block = True
        brace_depth = line.count('{') - line.count('}')
        # 找到 if (m_snapCounter 这一行的缩进
        indent = len(line) - len(line.lstrip())
        continue
    
    if in_snap_block:
        brace_depth += line.count('{') - line.count('}')
        if brace_depth <= 0:
            in_snap_block = False
            brace_depth = 0
        continue
    
    new_lines.append(line)

# 清理多余的空行（emit frameCaptured 后可能有多个空行）
cleaned = []
prev_empty = False
for line in new_lines:
    is_empty = line.strip() == ''
    if is_empty and prev_empty:
        continue
    cleaned.append(line)
    prev_empty = is_empty

with open('/home/loongson/ElderGuard/src/videowidget.cpp', 'w') as f:
    f.writelines(cleaned)

# 验证
with open('/home/loongson/ElderGuard/src/videowidget.cpp', 'r') as f:
    verify = f.read()

if 'm_snapCounter' in verify:
    print('FAIL: m_snapCounter still exists')
else:
    print('REVERT_OK')
"""

script_b64 = base64.b64encode(revert_script.encode()).decode()
cmd = f'echo {script_b64} | base64 -d | python3'
_, out, _ = ssh.exec_command(cmd)
result = out.read().decode('utf-8', errors='replace')
print("\n=== 删除结果 ===")
print(result)

# 验证
_, out, _ = ssh.exec_command("grep -c 'm_snapCounter' /home/loongson/ElderGuard/src/videowidget.cpp; grep -c 'm_snapCounter' /home/loongson/ElderGuard/src/videowidget.h")
print("=== 最终验证 ===")
print(out.read().decode('utf-8', errors='replace'))

# 显示恢复后的上下文
_, out, _ = ssh.exec_command("sed -n '265,280p' /home/loongson/ElderGuard/src/videowidget.cpp")
print("=== 恢复后代码 ===")
print(out.read().decode('utf-8', errors='replace'))

ssh.close()
