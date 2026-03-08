# Containerd Registry Configuration

Complete reference for configuring containerd v2.x to work with Harbor HTTP registries and transparent Docker Hub mirrors.

## ⚠️ CRITICAL: containerd v2.x Configuration Changes

**containerd v2.x introduced breaking changes in registry configuration:**

| Version | Config Path | Status |
|---------|-------------|--------|
| v1.x | `[plugins."io.containerd.grpc.v1.cri".registry]` | ✅ Works |
| v2.x | `[plugins."io.containerd.grpc.v1.cri".registry]` | ❌ **Deprecated - causes warnings** |
| v2.x | `[plugins."io.containerd.cri.v1.images".registry]` | ✅ **Required** |

**Symptom of wrong config:**
```
Ignoring unknown key in TOML for plugin ... key=registry plugin=io.containerd.grpc.v1.cri
```

**Fix:** Use `io.containerd.cri.v1.images` instead of `io.containerd.grpc.v1.cri`

## Configuration Methods

Containerd v2.x supports two methods for registry configuration:

1. **Config path method** (✅ Recommended): Separate `hosts.toml` files per registry
2. **Direct config method** (⚠️ Deprecated): All config in main `config.toml`

### Method 1: Config Path (✅ Recommended for v2.x)

This is the **only** method that reliably works with containerd v2.x for transparent mirrors.

### Directory Structure

```
/etc/containerd/certs.d/
├── docker.io/
│   └── hosts.toml
└── registry-1.docker.io/
    └── hosts.toml
```

### ⚠️ CRITICAL: Transparent Mirror Configuration

**For Docker Hub transparent mirrors with containerd v2.x, the `server` field MUST point to the official registry:**

**✅ CORRECT:**
```toml
server = "https://registry-1.docker.io"

[host."https://registry-1.docker.io"]
  capabilities = ["pull", "resolve"]

[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
  override_path = true
```

**❌ WRONG (will be ignored):**
```toml
server = "http://192.168.1.51:5500"  # WRONG!

[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
  skip_verify = true
```

**Why the CORRECT version works:**
- `server = "https://registry-1.docker.io"` tells containerd the official endpoint
- `[host."http://192.168.1.51:5500"]` with `override_path = true` redirects requests to the mirror
- containerd v2.x tries the mirror first, then falls back to official registry
- This is the **only** configuration that works with containerd v2.x transparent mirrors

**When to use the "direct" configuration (❌ WRONG above):**
- Never for transparent mirrors in containerd v2.x
- Only when accessing Harbor HTTP registry directly (not as a mirror)
- For direct Harbor access, see "Harbor HTTP Registries" section below

### Harbor HTTP Registries (Direct Access)

When accessing Harbor directly (not as a transparent mirror), use this configuration:

```toml
server = "http://192.168.1.51"

[host."http://192.168.1.51"]
  capabilities = ["pull", "resolve"]
  skip_verify = true
```

For **HTTPS registries** with self-signed certificates:

```toml
server = "https://192.168.1.51"

[host."https://192.168.1.51"]
  capabilities = ["pull", "resolve"]
  ca = "/etc/containerd/certs.d/192.168.1.51/ca.crt"
```

### Main Config File

Edit `/etc/containerd/config.toml`:

```toml
[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"
```

**Alternative location** (also works):
```toml
[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/docker/certs.d:/etc/containerd/certs.d"
```

## Method 2: Direct Configuration

**Not recommended for containerd v2.x** - deprecated syntax causes warnings.

If you must use direct config:

```toml
[plugins."io.containerd.cri.v1.images".registry.configs."192.168.1.51".tls]
  insecure_skip_verify = true

[plugins."io.containerd.cri.v1.images".registry.configs."192.168.1.51".auth]
  username = "admin"
  password = "Harbor12345"
```

## Complete config.toml Example

```toml
# /etc/containerd/config.toml

disabled_plugins = []

[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"

# Alternative: Direct configuration (not recommended)
# [plugins."io.containerd.cri.v1.images".registry.configs."192.168.1.51".tls]
#   insecure_skip_verify = true
```

## Testing Configuration

**1. Verify config is loaded:**
```bash
sudo containerd config dump | grep -A 5 'config_path'
```

**2. Test with ctr:**
```bash
sudo ctr images pull --plain-http 192.168.1.51/project/image:tag
```

**3. List pulled images:**
```bash
sudo ctr images ls | grep 192.168.1.51
```

**4. Test with Kubernetes:**
```bash
kubectl run test --image=192.168.1.51/project/image:tag --restart=Never
kubectl logs test
```

## Common Issues

### Transparent Mirror Not Working (Pulls Directly from Docker Hub)

**Symptom:**
- Kubernetes Pods take long time to pull images
- Mirror logs show no activity
- containerd logs show connections to `registry-1.docker.io`

**Root Cause:** `server` field in `hosts.toml` points to mirror instead of official registry

**Fix:**
```bash
# WRONG (causes mirror to be ignored):
sudo tee /etc/containerd/certs.d/docker.io/hosts.toml << 'EOF'
server = "http://192.168.1.51:5500"  # ❌ WRONG!
[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
EOF

# CORRECT (mirror works):
sudo tee /etc/containerd/certs.d/docker.io/hosts.toml << 'EOF'
server = "https://registry-1.docker.io"  # ✅ CORRECT!
[host."https://registry-1.docker.io"]
  capabilities = ["pull", "resolve"]
[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
  override_path = true
EOF
```

**Restart containerd after fixing:**
```bash
sudo systemctl restart containerd
```

### "Ignoring unknown key in TOML" Warning

**Symptom:**
```
Ignoring unknown key in TOML for plugin error="strict mode" key="registry configs 192.168.1.51" plugin=io.containerd.grpc.v1.cri
```

**Cause:** Using deprecated syntax `io.containerd.grpc.v1.cri` instead of `io.containerd.cri.v1`

**Fix:** Update `/etc/containerd/config.toml`:
```toml
# WRONG (deprecated in v2.x):
[plugins."io.containerd.grpc.v1.cri".registry]
  config_path = "/etc/containerd/certs.d"

# CORRECT (v2.x syntax):
[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"
```

### Config Silently Ignored

**Symptom:** containerd still tries HTTPS despite config

**Cause:** Wrong config path or config_path not set

**Fix:**
1. Verify config_path is set in config.toml
2. Check hosts.toml exists in correct directory
3. Restart containerd: `sudo systemctl restart containerd`

### "failed to resolve reference"

**Symptom:** Image pull fails with reference resolution error

**Cause:** Registry not in /etc/hosts or DNS not resolving

**Fix:** Add to `/etc/hosts`:
```bash
192.168.1.51 registry.example.com
```

## Multiple Registries

Configure multiple registries by creating separate directories:

```bash
/etc/containerd/certs.d/
├── 192.168.1.51/
│   └── hosts.toml
├── harbor.example.com/
│   └── hosts.toml
└── gcr.io/
    └── hosts.toml
```

## Authentication

For private registries, add credentials to hosts.toml:

```toml
server = "http://192.168.1.51"

[host."http://192.168.1.51"]
  capabilities = ["pull", "resolve"]
  skip_verify = true

[host."http://192.168.1.51".auth]
  username = "admin"
  password = "Harbor12345"
```

**Or use Kubernetes imagePullSecrets** (recommended):
```bash
kubectl create secret docker-registry harbor-creds \
  --docker-server=192.168.1.51 \
  --docker-username=admin \
  --docker-password=Harbor12345
```

## Version-Specific Notes

### containerd v1.x

Use deprecated syntax:
```toml
[plugins."io.containerd.grpc.v1.cri".registry]
  config_path = "/etc/containerd/certs.d"
```

### containerd v2.x (Current)

Use new syntax:
```toml
[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"
```

## Debug Commands

```bash
# Check containerd version
containerd --version

# View active config
sudo containerd config dump

# Test registry access
sudo ctr images pull --help | grep plain-http

# Check logs
sudo journalctl -u containerd -n 50

# Restart containerd
sudo systemctl restart containerd
```
