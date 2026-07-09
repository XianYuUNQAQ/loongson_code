import paramiko, sys, io, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
HOST = '192.168.1.103'
USER = 'loongson'
PASS = 'loongson'

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, port=22, username=USER, password=PASS, timeout=30, banner_timeout=30, auth_timeout=30)

print("=== 编译 ElderGuard ===")
_, out, _ = ssh.exec_command('cd /home/loongson/ElderGuard && qmake && make -j4 2>&1', timeout=120)
result = out.read().decode('utf-8', errors='replace')
print(result)

# 检查编译结果
print("\n=== 编译结果检查 ===")
_, out, _ = ssh.exec_command('ls -la /home/loongson/ElderGuard/bin/ElderGuard')
print(out.read().decode('utf-8', errors='replace'))

# 部署到运行目录
print("\n=== 部署 ===")
_, out, _ = ssh.exec_command('cp /home/loongson/ElderGuard/bin/ElderGuard /home/loongson/Desktop/ElderGuard/ElderGuard && echo "deployed OK"')
print(out.read().decode('utf-8', errors='replace'))

# 检查 Desktop 版本的日期
_, out, _ = ssh.exec_command('ls -la /home/loongson/Desktop/ElderGuard/ElderGuard')
print(out.read().decode('utf-8', errors='replace'))

ssh.close()
