import ast,json,os,re,sys,socket,subprocess,time,threading,platform
def load(p):
 s=open(p,encoding="utf-8").read()
 a=s.index("# BEGIN TIM-147 subject routing"); b=s.index("# END TIM-147 subject routing")
 ns=dict(globals()); ns["__file__"]=os.path.abspath(p)
 exec(s[a:b],ns)
 return ns

def replay(ns,items):
 hist=[]; out=[]
 for msg,reply in items:
  prev,pending=ns["sr_history"](hist)
  out.append(ns["sr_decide"](msg,prev,pending))
  hist += [{"role":"user","content":msg},{"role":"assistant","content":reply}]
 return out

for p in sys.argv[1:]:
 ns=load(p)
 d=ns["sr_decide"]
 first="/ana scan this system, diagnose root cause analysis, and offer solution on why my desktop dropped and I had to reboot. Go"
 second="/ana This system is linux one, Two it doesn't have an agent on wazuh yet so you are reading the wrong thing."
 cases=[(first,"local"),(second,"local"),("/ana why did everything freeze","ambiguous"),
 ('/isaac 16adffd86a is this us','lab'),
 ('/isaac acknowledge 16adffd86a','lab'),
 ('/isaac any new alerts','lab'),
 ('/ana why is the internet down','lab'),
 ('/ana why did daily-digest fail','lab'),
 ('/isaac 0123456789','lab'),
 ('/isaac ack 16adffd86a','lab'),
 ('/isaac check baselines','lab'),
 ('/isaac any drift','lab'),
 ('/isaac is this us','lab'),
 ('/isaac summarize recent security findings','lab'),
 ('/ana wifi keeps dropping','lab'),
 ('/ana is the router down','lab'),
 ('/ana switch ports flapping','lab'),
 ('/ana network outage','lab'),
 ('/ana authelia login fails','lab'),
 ('/ana samba share missing','lab'),
 ('/ana qwen is slow','lab'),
 ('/ana ct 210 memory high','lab'),
 ('/ana osint-digest failed','lab'),
 ('/ana anomaly-engine failed','lab'),
 ("/isaac check security on my laptop","local"),("/ana steam keeps crashing","local"),
 ("/ana why is proxmox slow","lab"),("/isaac check attack story","lab"),
 ("/ana dc02 is unreachable","lab"),("/ana dns stopped resolving","lab"),
 ("/isaac review the lab","lab"),("/ana fw-edge firewall dropped traffic","lab"),
 ("/ana host=cap is down","lab"),("/ana apply","local")]
 for msg,want in cases:
  got=d(msg); assert got==want,(p,msg,got,want)
 got=replay(ns,[(first,"report"),(second,"report"),("/ana what else could cause it?","report"),
                ("/ana now check proxmox","Confirmation required. Reply /ana apply to run or /ana cancel to drop."),
                ("/ana could the network be involved?","report"),
                ("/ana apply","done"),("/ana now check my desktop","report")])
 # The follow-up above replaces the pending state because its reply contains no pending marker.
 assert got[:5]==["local","local","local","lab","lab"],got
 assert got[-1]=="local",got
 got=replay(ns,[("/ana proxmox failure","_/ana · pending fix saved; confirmation required._ Reply /ana apply."),
                ("/ana cancel","cancelled"),("/ana apply","none")])
 assert got==["lab","lab","local"],got
 got=replay(ns,[("/ana proxmox failure","Reply /ana apply to run."),("/ana check my desktop","local report"),("/ana apply","done")])
 assert got==["lab","local","lab"],got
 assert not ns["_sr_requested_fix"](first.split(" ",1)[1])
 assert ns["_sr_requested_fix"]("fix the audio service")
 assert ns["sr_tool_block"]({"fix":False},"write_file",{"path":"/tmp/x"})
 cmd="/usr" 
 assert d("/isaac any new alerts",previous="local")=="lab"
 assert d("/isaac check security on my desktop")=="local"
 assert d("/ana which system is affected?","local")=="local"
 allowed=[
  "journalctl -b -1 -n 20; nvidia-smi && ip addr",
  "sensors; lsblk; lsusb",
  "awk '{print $1,$2 > 3}' /tmp/log | rg error",
  "wpctl status && pactl info && pactl list sinks",
  "kscreen-doctor -o",
  "Get-WinEvent -LogName System -MaxEvents 10; Get-Process | Select-Object -First 5",
  "sudo -n dmesg 2>&1 | grep -i error",
  "cat /etc/os-release > /dev/null",
  "grep -n 'rm -rf' /var/log/syslog",
 ]
 blocked=[
  "rm -rf /tmp/old", "echo hi; touch /tmp/changed", "sudo -n systemctl restart nginx",
  "echo changed > /tmp/file", "sed -i 's/a/b/' /tmp/file",
  "bash -c 'kill 123'", "wpctl set-volume @DEFAULT_AUDIO_SINK@ 0",
  "pactl set-sink-mute 0 1", "kscreen-doctor output.DP-1.disable",
  "ip link set eth0 down", "Stop-Process -Name explorer", "find /tmp -delete",
 ]
 diag={"fix":False}
 for cmd in allowed:
  assert ns["sr_tool_block"](diag,"run_command",{"command":cmd}) is None,(p,"should allow",cmd)
 for cmd in blocked:
  assert ns["sr_tool_block"](diag,"run_command",{"command":cmd}),(p,"should block",cmd)
 for action in ("approvals","activity"):
  assert ns["sr_tool_block"](diag,"lab",{"action":action}) is None
 assert ns["sr_tool_block"](diag,"lab",{"action":"ask","request":"/ana why is proxmox slow --plan-only"}) is None
 assert ns["sr_tool_block"](diag,"lab",{"action":"run_shell","host":"pve","command":"uptime; df -h"}) is None
 assert ns["sr_tool_block"](diag,"lab",{"action":"run_shell","host":"pve","command":"reboot"})
 assert ns["sr_tool_block"](diag,"lab",{"action":"ask","request":"/ana apply"})
 assert "action=ask" in ns["sr_prompt"]("/ana why did everything freeze","evidence")
 assert "Perform a real root-cause analysis" in ns["sr_prompt"]("/ana check my desktop","evidence").replace("perform a real","Perform a real")
 print("routing tests passed:",os.path.basename(p))

