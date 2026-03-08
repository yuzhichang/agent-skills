# kubectl debug Registry Mirror Issues

## Problem: kubectl debug fails with IPv6 timeout

When using `kubectl debug` to create debugging pods on Kubernetes nodes, image pull fails with IPv6 timeout errors:

```
failed to pull and unpack image "docker.io/library/busybox:latest":
failed to resolve image: failed to do request:
Head "https://registry-1.docker.io/v2/library/busybox/manifests/latest":
dial tcp [2a03:2880:f117:83:face:b00c:0:25de]:443: i/o timeout
```

**Why this happens:**
- Regular pods use containerd's registry mirror configuration correctly
- `kubectl debug` creates temporary debugging pods that may bypass normal containerd config paths
- If registry mirror is not configured at the containerd CRI plugin level, these pods try direct connections
- IPv6 connections to Docker Hub timeout while IPv4 would work

## Root Cause Analysis

### Issue 1: Configuration Conflict - mirrors vs config_path

**Error:**
```
failed to load plugin: invalid cri image config:
`mirrors` cannot be set when `config_path` is provided
```

**Explanation:**
containerd CRI plugin supports TWO configuration methods that **cannot be used simultaneously**:

1. **`mirrors` method**: Direct endpoint configuration in config.toml
2. **`config_path` method**: Load hosts.toml files from directory

When both are specified, containerd fails to load the CRI plugin, causing:
- CRI service unavailable
- kubelet cannot connect to containerd
- Node becomes NotReady
- All pod operations fail

**What happened:**
Initial configuration attempted to set both:
```toml
[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"  # ❌ Conflicts!

  [plugins."io.containerd.cri.v1.images".registry.mirrors."docker.io"]
    endpoint = ["http://192.168.1.51:5500", "https://registry-1.docker.io"]  # ❌ Conflicts!
```

This caused the CRI plugin to fail loading.

### Issue 2: HTTP-only Registry Requires Special TLS Config

Even when using `config_path` method with hosts.toml files, HTTP-only registries require explicit TLS configuration:

```toml
[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"

  # Required for HTTP registry proxy
  [plugins."io.containerd.cri.v1.images".registry.configs."192.168.1.51:5500".tls]
    insecure_skip_verify = true
```

Without this TLS config, containerd tries HTTPS and fails with "server gave HTTP response to HTTPS client".

## Solution: Use config_path Method with TLS Config

### Step 1: Create containerd drop-in config

Create `/etc/containerd/conf.d/registry-mirror.toml`:

```toml
# Containerd registry mirror configuration
# Using config_path method with hosts.toml files
# HTTP-only internal registry proxy at 192.168.1.51:5500

[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"

  # Disable TLS verification for HTTP registry proxy
  [plugins."io.containerd.cri.v1.images".registry.configs."192.168.1.51:5500".tls]
    insecure_skip_verify = true
```

**Critical points:**
- ✅ Use `config_path` (NOT `mirrors`)
- ✅ Configure TLS with `insecure_skip_verify` for HTTP registries
- ✅ Use as drop-in in `/etc/containerd/conf.d/` (loaded automatically via `imports` in main config)
- ❌ Do NOT include `[plugins."io.containerd.cri.v1.images".registry.mirrors]` section

### Step 2: Configure hosts.toml

Create `/etc/containerd/certs.d/registry-1.docker.io/hosts.toml`:

```toml
server = "https://registry-1.docker.io"

[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
  skip_verify = true

[host."https://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
  skip_verify = true
```

Also create for docker.io alias:
```bash
sudo mkdir -p /etc/containerd/certs.d/docker.io
sudo cp /etc/containerd/certs.d/registry-1.docker.io/hosts.toml \
        /etc/containerd/certs.d/docker.io/hosts.toml
```

### Step 3: Restart containerd

```bash
sudo systemctl restart containerd
```

### Step 4: Verify CRI is working

```bash
# Should output version info without errors
sudo crictl version
```

Expected output:
```
RuntimeVersion:  v2.2.1
RuntimeApiVersion:  v1
```

If you see errors like "unknown service runtime.v1.RuntimeService", the CRI plugin failed to load.

### Step 5: Test with kubectl debug

```bash
kubectl debug node/<nodename> -it --image=busybox:latest -- sh
```

Expected pod events:
```
Normal  Pulling  kubelet  Pulling image "busybox:latest"
Normal  Pulled   kubelet  Successfully pulled image "busybox:latest" in 794ms
Normal  Created  kubelet  Container created
Normal  Started  kubelet  Container started
```

## Deployment Script

To deploy to all nodes:

```bash
#!/bin/bash
for node in inf26 inf51 inf56 inf96; do
  echo "=== Configuring $node ==="

  # Create drop-in config
  cat << 'EOF' | ssh $node "sudo tee /etc/containerd/conf.d/registry-mirror.toml"
[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"
  [plugins."io.containerd.cri.v1.images".registry.configs."192.168.1.51:5500".tls]
    insecure_skip_verify = true
EOF

  # Configure hosts.toml for Docker Hub
  ssh $node "sudo mkdir -p /etc/containerd/certs.d/registry-1.docker.io"
  cat << 'EOF' | ssh $node "sudo tee /etc/containerd/certs.d/registry-1.docker.io/hosts.toml"
server = "https://registry-1.docker.io"
[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
  skip_verify = true
[host."https://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
  skip_verify = true
EOF

  # Create docker.io alias
  ssh $node "sudo mkdir -p /etc/containerd/certs.d/docker.io"
  ssh $node "sudo cp /etc/containerd/certs.d/registry-1.docker.io/hosts.toml /etc/containerd/certs.d/docker.io/hosts.toml"

  # Restart containerd
  ssh $node "sudo systemctl restart containerd"

  echo "✓ $node configured"
done
```

## Key Learnings

1. **containerd registry configuration is mutually exclusive**:
   - Method 1: `config_path` + hosts.toml files (recommended, more flexible)
   - Method 2: `mirrors` + endpoint arrays (simpler, but conflicts with config_path)
   - **Cannot use both methods simultaneously**

2. **kubectl debug behavior**:
   - Uses kubelet's container runtime configuration
   - Affected by CRI plugin configuration
   - Requires properly configured registry mirrors

3. **HTTP-only registry requirements**:
   - Must specify `http://` prefix in hosts.toml
   - Must set `skip_verify = true` in hosts.toml
   - Must configure `[registry.configs."<registry>:<port>".tls]` with `insecure_skip_verify = true`

## Troubleshooting

### CRI Plugin Not Loading

**Symptom:**
```
failed to load plugin: invalid cri image config:
`mirrors` cannot be set when `config_path` is provided
```

**Check:**
```bash
sudo journalctl -u containerd -n 50 | grep -i "cri\|error"
```

**Fix:** Remove mirrors section from drop-in config, keep only config_path.

### Node NotReady After Config Change

**Symptom:**
```
kubectl get nodes
# Node shows NotReady
kubectl describe node <nodename> | grep Ready
# Reason: KubeletNotReady
# Message: container runtime is down
```

**Check:**
```bash
ssh <nodename> "sudo crictl version"
# Should show RuntimeVersion
```

**Fix:** Verify containerd CRI plugin loaded correctly by checking logs.

### kubectl debug Still Fails

**Symptom:** ImagePullBackOff with timeout errors

**Check:**
```bash
kubectl describe pod <debug-pod> | grep -A 5 Events
```

**Fix:** Ensure hosts.toml exists in BOTH:
- `/etc/containerd/certs.d/registry-1.docker.io/hosts.toml`
- `/etc/containerd/certs.d/docker.io/hosts.toml` (alias)

### Verify Registry Mirror is Being Used

**Check containerd logs:**
```bash
sudo journalctl -u containerd -f | grep -i "192.168.1.51:5500"
```

Should see image pull requests going to the mirror, not directly to Docker Hub.

## Comparison: kubectl debug vs Regular Pods

| Feature | Regular Pods | kubectl debug Pods |
|---------|--------------|-------------------|
| Uses containerd config | ✅ Yes | ✅ Yes |
| Requires CRI plugin | ✅ Yes | ✅ Yes |
| Uses config_path | ✅ Yes | ✅ Yes |
| Sensitive to config conflicts | ⚠️ May work | ❌ **Very sensitive** |
| Fallback to direct registry | Sometimes | ❌ No fallback |

**Key difference:** `kubectl debug` pods have no fallback mechanism. If registry mirror is misconfigured, they fail immediately with timeout errors. Regular pods may sometimes work with partial configs.

## References

- Main containerd config: [CONTAINERD_CONFIG.md](CONTAINERD_CONFIG.md)
- Docker Hub mirror setup: [DOCKER_HUB_MIRROR.md](DOCKER_HUB_MIRROR.md)
