import paramiko, time

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('192.168.1.103', port=22, username='loongson', password='loongson', timeout=15)

channel = ssh.invoke_shell()
time.sleep(1)
channel.recv(4096)

# Kill ElderGuard (OpenCV can't use camera anyway on this system)
channel.send("pkill -9 -f ElderGuard 2>/dev/null; echo 'killed ElderGuard'\n")
time.sleep(2)
output = ""
while channel.recv_ready():
    output += channel.recv(4096).decode(errors='replace')
print(output)

# Kill all ffmpeg to clean up
channel.send("pkill -9 -f ffmpeg 2>/dev/null; sleep 1; fuser /dev/video0 2>/dev/null || echo 'video0 free'\n")
time.sleep(2)
output = ""
while channel.recv_ready():
    output += channel.recv(4096).decode(errors='replace')
print("VIDEO0:", output)

# Restart mobile_dashboard to pick up clean camera
channel.send("pkill -f mobile_dashboard 2>/dev/null; sleep 2; echo done\n")
time.sleep(3)
output = ""
while channel.recv_ready():
    output += channel.recv(4096).decode(errors='replace')

channel.send("cd /home/loongson/Desktop/ElderGuard && nohup python3 mobile_dashboard_v3.py > /tmp/mobile_dashboard_v3.log 2>&1 &\nsleep 4\n")
time.sleep(6)
output = ""
while channel.recv_ready():
    output += channel.recv(8192).decode(errors='replace')
print("RESTART:", output[-500:])

# Check status
channel.send("pgrep -af mobile_dashboard\n")
time.sleep(1)
output = ""
while channel.recv_ready():
    output += channel.recv(4096).decode(errors='replace')
print("MOBILE PID:", output)

channel.send("ss -tlnp 2>/dev/null | grep 5000\n")
time.sleep(1)
output = ""
while channel.recv_ready():
    output += channel.recv(4096).decode(errors='replace')
print("PORT:", output)

channel.send("ls -la /tmp/mobile_camera_snap.jpg /tmp/camera_snap.jpg 2>/dev/null\n")
time.sleep(1)
output = ""
while channel.recv_ready():
    output += channel.recv(4096).decode(errors='replace')
print("SNAPS:", output)

# Check mobile log
channel.send("tail -10 /tmp/mobile_dashboard_v3.log 2>/dev/null\n")
time.sleep(1)
output = ""
while channel.recv_ready():
    output += channel.recv(4096).decode(errors='replace')
print("LOG:", output)

# Now try to start ElderGuard with linuxfb (it will try camera but fail gracefully)
channel.send("cd /home/loongson/Desktop/ElderGuard && rm -f /tmp/camera_snap.jpg && ./ElderGuard -platform linuxfb 2>&1 &\nsleep 5\n")
time.sleep(7)
output = ""
while channel.recv_ready():
    output += channel.recv(8192).decode(errors='replace')
print("ELDERGUARD:", output[-1500:])

channel.send("pgrep -a ElderGuard\n")
time.sleep(1)
output = ""
while channel.recv_ready():
    output += channel.recv(4096).decode(errors='replace')
print("ELDER PID:", output)

channel.send("ls -la /tmp/camera_snap.jpg /tmp/mobile_camera_snap.jpg 2>/dev/null\n")
time.sleep(1)
output = ""
while channel.recv_ready():
    output += channel.recv(4096).decode(errors='replace')
print("SNAPS FINAL:", output)

channel.close()
ssh.close()
