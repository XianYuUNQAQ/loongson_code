import paramiko

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('192.168.1.103', port=22, username='loongson', password='loongson', timeout=15)

def run_cmd(cmd):
    stdin, stdout, stderr = ssh.exec_command(cmd, timeout=10)
    out = stdout.read().decode(errors='replace')
    return out

# Check ElderGuard log
out = run_cmd('tail -30 /tmp/elderguard/elderguard_qt.log 2>/dev/null')
print("=== ElderGuard log ===")
print(out if out else "NO LOG")

# Try starting manually and capture error
out = run_cmd('cd /home/loongson/Desktop/ElderGuard && DISPLAY=:0 ./ElderGuard 2>&1 & sleep 4; pgrep -a ElderGuard')
print("=== start attempt ===")
print(out if out else "STILL NOT RUNNING")

# Check DISPLAY
out = run_cmd('echo $DISPLAY; who; ps aux | grep -i Xorg | head -3')
print("=== display info ===")
print(out)

ssh.close()
