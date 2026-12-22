# 恢复 Docker 连接

> 适用环境：VMware Workstation 里的 Ubuntu 虚拟机（`192.168.3.120`），Docker 里跑着
> `rag-project-postgres-1`（5432）和 `rag-project-redis-1`（6379）。

## 现象

虚拟机**挂起/恢复**（或宿主机休眠）之后，Windows 连不上 `192.168.3.120:5432` / `:6379`，
表现为连接超时。在 Ubuntu 里检查会看到：

```bash
ip -br addr | grep -E "br-|docker0"
# br-640f08520306  DOWN      ← 没有任何 IP
# br-945214fa0734  DOWN
# docker0          DOWN

ip route | grep -E "172\.(18|19)"
# 输出为空（没有 172.18.0.0/16 和 172.19.0.0/16 的路由）

for v in /sys/class/net/veth*; do
  echo "$v master=$(basename $(readlink $v/master 2>/dev/null) 2>/dev/null || echo NONE)"
done
# master 全是 NONE（veth 没有挂回网桥）
```

注意：此时 `docker ps` 里的容器可能仍显示 `Up ... (healthy)`，容器内部正常，
`docker-proxy` 也在监听，但宿主机到容器网段没有路由，所以外部一律连不上。

**原因**：挂起恢复后 Docker 的网桥状态丢失（网桥无 IP、veth 脱挂），
不是防火墙问题（`ufw` 不活动、`iptables INPUT` 为空）。同时 DHCP 可能重新分配 IP，
如果虚拟机 IP 变了，`.env` 里的地址也要跟着改。

## 立即恢复

在 Ubuntu 虚拟机的终端执行：

```bash
sudo systemctl restart docker
sleep 8
ip route | grep -E "172\.(18|19)"
```

预期输出（两条路由都回来）：

```
172.18.0.0/16 dev br-945214fa0734 proto kernel scope link src 172.18.0.1
172.19.0.0/16 dev br-640f08520306 proto kernel scope link src 172.19.0.1
```

再确认容器和端口：

```bash
docker ps
timeout 3 bash -c 'exec 3<>/dev/tcp/192.168.3.120/5432' && echo "5432 OK" || echo "FAIL"
timeout 3 bash -c 'exec 3<>/dev/tcp/192.168.3.120/6379' && echo "6379 OK" || echo "FAIL"
```

然后从 Windows 验证：

```powershell
Test-NetConnection 192.168.3.120 -Port 5432
Test-NetConnection 192.168.3.120 -Port 6379
```

数据在 Docker 的 named volume（`postgres_data` / `redis_data`）里，重启容器不会丢数据。

## 永久解决

### 方案 A：不用挂起，用真正的关机/重启

恢复后用 VMware 菜单「虚拟机 → 电源 → 关闭客户机 / 重新启动客户机」
（或在 Ubuntu 里 `sudo reboot`）正常关机。真正重启时 dockerd 会重新初始化网桥，不会出这个问题。

### 方案 B：挂起恢复后自动修复（定时自检）

装一个小定时器，每分钟检查一次 rag 网桥是否还有 `172.19.0.1`，丢了就自动重启 docker：

```bash
sudo tee /usr/local/bin/docker-net-heal.sh > /dev/null <<'EOF'
#!/bin/bash
# 挂起恢复后 docker 网桥可能丢失地址/veth，自动检测并重启 docker 修复
BR="br-640f08520306"
GW="172.19.0.1"
if systemctl is-active --quiet docker && [ -d "/sys/class/net/$BR" ]; then
  if ! ip -4 addr show dev "$BR" 2>/dev/null | grep -q "inet $GW/"; then
    logger -t docker-net-heal "bridge $BR missing $GW, restarting docker"
    systemctl restart docker
  fi
fi
EOF
sudo chmod +x /usr/local/bin/docker-net-heal.sh

sudo tee /etc/systemd/system/docker-net-heal.service > /dev/null <<'EOF'
[Unit]
Description=Check Docker bridge networking and heal if broken

[Service]
Type=oneshot
ExecStart=/usr/local/bin/docker-net-heal.sh
EOF

sudo tee /etc/systemd/system/docker-net-heal.timer > /dev/null <<'EOF'
[Unit]
Description=Periodically check Docker bridge networking

[Timer]
OnBootSec=30s
OnUnitActiveSec=60s
AccuracySec=10s

[Install]
WantedBy=timers.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now docker-net-heal.timer
```

检查定时器状态：`systemctl list-timers | grep docker-net-heal`。

## 附：虚拟机 IP 配置

虚拟机 `ens33` 已配置为静态 IP（防 DHCP 飘移）：

```bash
sudo nmcli con mod "有线连接 1" \
  ipv4.method manual \
  ipv4.addresses 192.168.3.120/24 \
  ipv4.gateway 192.168.3.1 \
  ipv4.dns "223.5.5.5 114.114.114.114"
sudo nmcli con up "有线连接 1"
```

如果 IP 以后又变了，需要同步修改 Windows 项目根目录 `.env` 里的三处：

- `POSTGRES_HOST=192.168.3.120`
- `REDIS_HOST=192.168.3.120`
- `TEST_DATABASE_URL=...@192.168.3.120:5432/rag_test`

## 排查备忘

```bash
# 1. 路由表（应有 172.18 / 172.19 两条）
ip route

# 2. 网桥状态（应有 UP 且带 IP）
ip -br addr | grep -E "br-|docker0"

# 3. 监听（docker-proxy 在 0.0.0.0:5432 / 0.0.0.0:6379）
sudo ss -tlnp | grep -E '5432|6379'

# 4. 容器内部是否正常
docker exec rag-project-postgres-1 pg_isready -U rag
docker exec rag-project-redis-1 redis-cli ping

# 5. 是否真正重启过（若 boot 0 一直持续不息，说明只是挂起恢复）
journalctl --list-boots | tail -3
who -b
```
