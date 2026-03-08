# Docker Hub Mirror vs Harbor Proxy Cache

Complete comparison and implementation guide for Docker Hub caching solutions.

## Overview: Two Different Approaches

When you need to cache Docker Hub images locally, there are **two fundamentally different approaches**:

1. **Docker Registry Mirror** (standalone registry v2 with pull-through cache)
2. **Harbor Proxy Cache** (Harbor project-based proxy cache)

They serve similar purposes but work in **completely different ways** and are **not interchangeable**.

---

## Quick Comparison

| Aspect | Docker Registry Mirror | Harbor Proxy Cache |
|--------|----------------------|-------------------|
| **Component** | Standalone `registry:2` container | Harbor project with upstream registry |
| **Docker daemon config** | `registry-mirrors` in daemon.json | No special config needed |
| **Usage** | `docker pull alpine:latest` (automatic!) | `docker pull harbor/project/library/alpine:latest` |
| **Path mapping** | Transparent: `/v2/library/alpine` → `https://registry-1.docker.io/v2/library/alpine` | Project-based: `/docker-hub-cache/library/alpine` |
| **Implementation** | Native Docker Registry v2 feature | Harbor-specific implementation |
| **API Compatibility** | 100% Docker Hub API compatible | Harbor API (not Docker Hub compatible) |
| **Can replace Docker Hub** | ✅ YES - transparent mirror | ❌ NO - requires explicit path |
| **Best for** | General Docker usage, transparent caching | Organized caching, Harbor integration |
| **Multi-registry support** | ✅ YES (separate mirrors) | ✅ YES (separate projects) |

---

## Transparent Mirrors for Other Registries

**YES!** You can create transparent mirrors for **any** Docker registry, not just Docker Hub.

### Supported Registries

Common registries that work with transparent mirrors:

| Registry | Hostname | Example Usage |
|----------|----------|---------------|
| **Docker Hub** | `docker.io` / `registry-1.docker.io` | `docker pull nginx:alpine` |
| **Quay.io** | `quay.io` | `docker pull quay.io/prometheus/alertmanager` |
| **GitHub CR** | `ghcr.io` | `docker pull ghcr.io/cli/cli` |
| **Google CR** | `gcr.io` | `docker pull gcr.io/distroless/static` |
| **AWS ECR** | `*.dkr.ecr.*.amazonaws.com` | `docker pull 123456.dkr.ecr.us-east-1.amazonaws.com/myapp` |
| **Azure CR** | `*.azurecr.io` | `docker pull myregistry.azurecr.io/myapp` |

### Architecture

```
┌─────────────────────────────────────────────────────┐
│              Mirror Server (inf51)                   │
├─────────────────────────────────────────────────────┤
│                                                     │
│  ┌──────────────┐  ┌──────────────┐  ┌───────────┐ │
│  │ Port: 5500   │  │ Port: 5501   │  │ Port: 5502│ │
│  │ Docker Hub   │  │ Quay.io      │  │ GCR       │ │
│  │ Mirror       │  │ Mirror       │  │ Mirror    │ │
│  └──────────────┘  └──────────────┘  └───────────┘ │
└─────────────────────────────────────────────────────┘
         │                  │                 │
         ↓                  ↓                 ↓
   registry-1.docker.io  quay.io          gcr.io
```

### Implementation: Multiple Registry Mirrors

#### Example: Mirror for Quay.io

**1. Deploy Quay mirror:**
```bash
ssh inf51 "mkdir -p /data/quay-mirror"

ssh inf51 "sudo tee /data/quay-mirror/config.yml > /dev/null << 'EOF'
version: 0.1
log:
  level: info
storage:
  cache:
    layerinfo: inmemory
  filesystem:
    rootdirectory: /var/lib/registry
  delete:
    enabled: true
http:
  addr: :5501
proxy:
  remoteurl: https://quay.io
EOF"
```

**2. Start Quay mirror container:**
```bash
ssh inf51 "docker run -d \
  --name quay-mirror \
  --restart always \
  -p 5501:5501 \
  -e HTTP_PROXY=http://192.168.1.29:7890 \
  -e HTTPS_PROXY=http://192.168.1.29:7890 \
  -e NO_PROXY=127.0.0.1,localhost,192.168.1.51 \
  -v /data/quay-mirror/config.yml:/etc/docker/registry/config.yml \
  -v /data/quay-mirror/data:/var/lib/registry \
  registry:2"
```

**3. Configure containerd for Quay mirror:**
```bash
sudo mkdir -p /etc/containerd/certs.d/quay.io

sudo tee /etc/containerd/certs.d/quay.io/hosts.toml << 'EOF'
server = "https://quay.io"

[host."https://quay.io"]
  capabilities = ["pull", "resolve"]

[host."http://192.168.1.51:5501"]
  capabilities = ["pull", "resolve"]
  override_path = true
EOF
```

**4. Test:**
```bash
# Remove image to force fresh pull
sudo ctr images rm quay.io/prometheus/alertmanager:latest

# Pull (should use mirror)
sudo ctr images pull quay.io/prometheus/alertmanager:latest

# Check mirror logs
ssh inf51 "docker logs quay-mirror | grep prometheus"
```

#### Example: Mirror for GitHub Container Registry (ghcr.io)

**1. Deploy ghcr mirror:**
```bash
ssh inf51 "mkdir -p /data/ghcr-mirror"

ssh inf51 "sudo tee /data/ghcr-mirror/config.yml > /dev/null << 'EOF'
version: 0.1
log:
  level: info
storage:
  cache:
    layerinfo: inmemory
  filesystem:
    rootdirectory: /var/lib/registry
  delete:
    enabled: true
http:
  addr: :5502
proxy:
  remoteurl: https://ghcr.io
EOF"
```

**2. Start ghcr mirror container:**
```bash
ssh inf51 "docker run -d \
  --name ghcr-mirror \
  --restart always \
  -p 5502:5502 \
  -e HTTP_PROXY=http://192.168.1.29:7890 \
  -e HTTPS_PROXY=http://192.168.1.29:7890 \
  -e NO_PROXY=127.0.0.1,localhost,192.168.1.51 \
  -v /data/ghcr-mirror/config.yml:/etc/docker/registry/config.yml \
  -v /data/ghcr-mirror/data:/var/lib/registry \
  registry:2"
```

**3. Configure containerd for ghcr mirror:**
```bash
sudo mkdir -p /etc/containerd/certs.d/ghcr.io

sudo tee /etc/containerd/certs.d/ghcr.io/hosts.toml << 'EOF'
server = "https://ghcr.io"

[host."https://ghcr.io"]
  capabilities = ["pull", "resolve"]

[host."http://192.168.1.51:5502"]
  capabilities = ["pull", "resolve"]
  override_path = true
EOF
```

**4. Restart containerd:**
```bash
sudo systemctl restart containerd
```

**5. Test with Kubernetes:**
```bash
cat << 'EOF' | kubectl apply -f -
apiVersion: v1
kind: Pod
metadata:
  name: test-ghcr-mirror
spec:
  containers:
  - name: cli
    image: ghcr.io/cli/cli:latest  # Will use mirror automatically!
    command: ["gh", "--version"]
  restartPolicy: Never
EOF

# Check if mirror was used
ssh inf51 "docker logs ghcr-mirror | grep cli"

# Clean up
kubectl delete pod test-ghcr-mirror
```

### Complete Multi-Registry Setup

**Mirror containers on inf51:**
```bash
# List all mirrors
ssh inf51 "docker ps --format 'table {{.Names}}\t{{.Ports}}' | grep mirror"

# Expected output:
# NAMES               PORTS
# docker-hub-mirror   0.0.0.0:5500->5500/tcp
# quay-mirror         0.0.0.0:5501->5501/tcp
# ghcr-mirror         0.0.0.0:5502->5502/tcp
```

**Containerd configuration on all Kubernetes nodes:**
```bash
# Structure:
/etc/containerd/certs.d/
├── docker.io/
│   └── hosts.toml      → Mirror: http://192.168.1.51:5500
├── quay.io/
│   └── hosts.toml      → Mirror: http://192.168.1.51:5501
└── ghcr.io/
    └── hosts.toml      → Mirror: http://192.168.1.51:5502
```

**Usage in Kubernetes:**
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: multi-registry-test
spec:
  containers:
  # Docker Hub (uses port 5500 mirror)
  - name: nginx
    image: nginx:alpine

  # Quay.io (uses port 5501 mirror)
  - name: prometheus
    image: quay.io/prometheus/prometheus:latest

  # GitHub CR (uses port 5502 mirror)
  - name: cli
    image: ghcr.io/cli/cli:latest
```

All images are **automatically cached** on first pull! ✨

### Important Notes

1. **Authentication**: If upstream registry requires authentication, the mirror itself cannot authenticate. Users must authenticate directly with the upstream registry or the mirror must be configured with credentials.

2. **Public registries only**: Pull-through cache works best with public registries. For private registries, consider using Harbor's replication feature instead.

3. **Storage**: Each mirror maintains its own cache. Monitor disk usage:
   ```bash
   ssh inf51 "du -sh /data/*/data"
   ```

4. **Port allocation**: Plan port usage carefully. Common pattern:
   - 5500: Docker Hub
   - 5501: Quay.io
   - 5502: ghcr.io
   - 5503: gcr.io
   - 5504+: Custom registries

5. **Proxy configuration**: All mirror containers need proxy environment variables if they're behind a firewall (like in our setup).

---

## Why Harbor Proxy Cache Cannot Be a Docker Hub Mirror

### The Root Cause: API Path Structure

**Docker Hub Mirror** expects this API structure:
```
GET /v2/library/alpine/manifests/latest
→ Proxies to: https://registry-1.docker.io/v2/library/alpine/manifests/latest
```

**Harbor Proxy Cache** uses this API structure:
```
GET /v2/docker-hub-cache/library/alpine/manifests/latest
→ Harbor intercepts "docker-hub-cache"
→ Routes to upstream registry
→ But path is: /v2/{project}/{image} not /v2/{image}
```

### Why This Matters

When Docker daemon's `registry-mirrors` is configured to point to a registry:

```json
{
  "registry-mirrors": ["http://192.168.1.51:5500"]
}
```

**Docker daemon behavior:**
1. User runs: `docker pull alpine:latest`
2. Docker daemon rewrites to: `192.168.1.51:5500/v2/library/alpine/manifests/latest`
3. Mirror registry proxies request to: `https://registry-1.docker.io/v2/library/alpine/manifests/latest`

**If you point to Harbor:**
1. User runs: `docker pull alpine:latest`
2. Docker daemon rewrites to: `192.168.1.51:5500/v2/library/alpine/manifests/latest`
3. Harbor expects: `192.168.1.51:5500/v2/{project}/library/alpine/manifests/latest`
4. **ERROR**: Harbor can't find project name in path → returns 404

### Key Difference Summary

| Aspect | Docker Registry Mirror | Harbor Proxy Cache |
|--------|----------------------|-------------------|
| **Request path** | `/v2/library/alpine/...` | `/v2/docker-hub-cache/library/alpine/...` |
| **Project in path?** | No | Yes (required) |
| **Docker Hub API compatible?** | ✅ Yes | ❌ No |
| **Can be registry-mirror?** | ✅ Yes | ❌ No |

**This is why Harbor Proxy Cache cannot serve as a transparent Docker Hub mirror.**

---

## Implementation: Docker Registry Mirror

### Architecture

```
docker pull alpine:latest
    ↓ (Docker daemon automatic redirection)
registry-mirrors: http://192.168.1.51:5500
    ↓
docker-hub-mirror container (registry:2)
    ↓ (proxy.remoteurl: https://registry-1.docker.io)
Fetches and caches from Docker Hub
```

### Deployment

**1. Create registry configuration:**
```bash
ssh inf51 "sudo tee /data/docker-registry/config.yml > /dev/null << 'EOF'
version: 0.1
log:
  level: info
storage:
  cache:
    layerinfo: inmemory
  filesystem:
    rootdirectory: /var/lib/registry
  delete:
    enabled: true
http:
  addr: :5500
proxy:
  remoteurl: https://registry-1.docker.io
EOF"
```

**2. Deploy registry container:**
```bash
ssh inf51 "docker run -d \
  --name docker-hub-mirror \
  --restart always \
  -p 5500:5500 \
  -e HTTP_PROXY=http://192.168.1.29:7890 \
  -e HTTPS_PROXY=http://192.168.1.29:7890 \
  -e NO_PROXY=127.0.0.1,localhost,192.168.1.51 \
  -v /data/docker-registry/config.yml:/etc/docker/registry/config.yml \
  -v /data/docker-registry/data:/var/lib/registry \
  registry:2"
```

**3. Configure Docker daemon on all nodes:**
```bash
sudo tee /etc/docker/daemon.json > /dev/null << 'EOF'
{
  "registry-mirrors": ["http://192.168.1.51:5500"],
  "insecure-registries": ["192.168.1.51:5500"]
}
EOF

sudo systemctl restart docker
```

**4. Configure containerd (for Kubernetes):**

Containerd **does NOT** support Docker daemon's `registry-mirrors` configuration. Instead, you must configure it to use the mirror as a registry endpoint with a special configuration.

**Create registry configuration directory:**
```bash
# On all Kubernetes nodes
sudo mkdir -p /etc/containerd/certs.d/docker.io
```

**Create hosts.toml for docker.io:**
```bash
sudo tee /etc/containerd/certs.d/docker.io/hosts.toml << 'EOF'
# CRITICAL: server must point to official registry, NOT mirror!
# Mirror is configured in host section below
server = "https://registry-1.docker.io"

[host."https://registry-1.docker.io"]
  capabilities = ["pull", "resolve"]

[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
  override_path = true
EOF
```

**Why this configuration works:**
- `server = "https://registry-1.docker.io"` tells containerd the official registry endpoint
- `[host."http://192.168.1.51:5500"]` configures the mirror with `override_path = true`
- containerd v2.x will try the mirror first, then fall back to the official registry
- This is the **correct** configuration for containerd v2.x with transparent mirrors

**Alternative simpler configuration (direct to mirror):**
```bash
sudo tee /etc/containerd/certs.d/docker.io/hosts.toml << 'EOF'
# Direct mirror configuration (no fallback)
server = "http://192.168.1.51:5500"

[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
  skip_verify = true
EOF
```

**Use this when:**
- Mirror is always available
- You don't need fallback to official registry
- Simpler configuration preferred

**Also configure for registry-1.docker.io (recommended):**
```bash
sudo mkdir -p /etc/containerd/certs.d/registry-1.docker.io

sudo tee /etc/containerd/certs.d/registry-1.docker.io/hosts.toml << 'EOF'
# CRITICAL: server must point to official registry, NOT mirror!
server = "https://registry-1.docker.io"

[host."https://registry-1.docker.io"]
  capabilities = ["pull", "resolve"]

[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
  override_path = true
EOF
```

**Why both docker.io AND registry-1.docker.io?**
- containerd may resolve `docker.io` to either hostname depending on DNS and configuration
- Configuring both ensures all Docker Hub requests are intercepted by the mirror
- Both files should have **identical** mirror configuration

**Update containerd main config** (`/etc/containerd/config.toml`):
```toml
[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"
```

**Restart containerd:**
```bash
sudo systemctl restart containerd
```

**5. Test with Kubernetes:**

**Test Pod (using Docker Hub image):**
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: test-mirror
spec:
  containers:
  - name: nginx
    image: nginx:alpine  # Will use mirror automatically!
    command: ["nginx", "-g", "daemon off;"]
  restartPolicy: Never
```

```bash
# Apply test pod
kubectl apply -f test-mirror.yaml

# Check pod status
kubectl get pod test-mirror

# Check if mirror was used
ssh inf51 "docker logs docker-hub-mirror | grep nginx"

# Clean up
kubectl delete pod test-mirror
```

**Expected mirror logs:**
```
response completed http.request.uri="/v2/library/nginx/manifests/alpine"
Adding new scheduler entry for library/nginx@sha256:...
```

**4. Test with Docker:**
```bash
# Remove image to force fresh pull
docker rmi alpine:latest

# Pull (automatically uses mirror)
docker pull alpine:latest

# Check mirror logs
ssh inf51 "docker logs docker-hub-mirror"
```

### Expected Log Output
```
Registry configured as a proxy cache to https://registry-1.docker.io
response completed" http.request.uri="/v2/library/alpine/manifests/latest"
```

---

## Implementation: Harbor Proxy Cache

### Architecture

```
docker pull 192.168.1.51/docker-hub-cache/library/alpine:latest
    ↓ (Explicit Harbor path)
Harbor: project = docker-hub-cache
    ↓
Harbor checks upstream registry (docker-hub-proxy)
    ↓
Fetches from https://registry-1.docker.io/v2/library/alpine/...
    ↓
Caches in project "docker-hub-cache"
```

### Deployment

**1. Configure Harbor proxy (in harbor.yml):**
```yaml
proxy:
  http_proxy: http://192.168.1.29:7890
  https_proxy: http://192.168.1.29:7890
  no_proxy: 127.0.0.1,localhost,192.168.1.51,core,redis,mysql,jobservice,registry,registryctl,portal,log,trivy
  components:
    - core
    - jobservice
    - trivy
```

**2. Restart Harbor:**
```bash
ssh inf51 "cd /opt/harbor && sudo ./install.sh"
```

**3. Create upstream registry via API:**
```bash
curl -s -u "admin:Harbor12345" -X POST "http://192.168.1.51/api/v2.0/registries" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "docker-hub-proxy",
    "type": "docker-hub",
    "url": "https://registry-1.docker.io"
  }'
```

**4. Create proxy cache project:**
```bash
curl -s -u "admin:Harbor12345" -X POST "http://192.168.1.51/api/v2.0/projects" \
  -H "Content-Type: application/json" \
  -d '{
    "project_name": "docker-hub-cache",
    "public": true,
    "registry_id": 3
  }'
```

**5. Test:**
```bash
# Must use full Harbor path
docker pull 192.168.1.51/docker-hub-cache/library/alpine:latest

# Verify image is cached
curl -s -u "admin:Harbor12345" \
  "http://192.168.1.51/api/v2.0/projects/docker-hub-cache/repositories" | \
  python3 -m json.tool
```

---

## Usage Comparison

### Docker Registry Mirror Usage

```bash
# Works exactly like pulling from Docker Hub
docker pull alpine:latest
docker pull nginx:alpine
docker pull redis:7-alpine

# No need to specify registry address
docker-compose up  # Uses mirror automatically

# Kubernetes also uses mirror automatically
kubectl run nginx --image=nginx:alpine
```

**✅ Transparent - no changes to existing workflows!**

### Harbor Proxy Cache Usage

```bash
# Must specify full Harbor path
docker pull 192.168.1.51/docker-hub-cache/library/alpine:latest
docker pull 192.168.1.51/docker-hub-cache/library/nginx:alpine

# Need to update all dockerfiles, docker-compose files, Kubernetes manifests
# Example Dockerfile:
FROM 192.168.1.51/docker-hub-cache/library/nginx:alpine

# Example Kubernetes:
image: 192.168.1.51/docker-hub-cache/library/nginx:alpine
```

**❌ Not transparent - requires changing all image references!**

---

## When to Use Which

### Use Docker Registry Mirror when:

1. **You want transparent caching**
   - No changes to existing workflows
   - Works with `docker pull alpine:latest`
   - No need to update Dockerfiles, docker-compose.yml, Kubernetes manifests

2. **You have general Docker usage**
   - Development teams pull various images
   - Unpredictable image usage patterns
   - Need to cache anything from Docker Hub

3. **You want Docker Hub-like experience**
   - Use Docker Hub normally
   - Mirror handles caching automatically
   - Fall back to direct pull if mirror is down

### Use Harbor Proxy Cache when:

1. **You want organized caching**
   - Separate projects for different upstream registries
   - Fine-grained access control per project
   - Integration with Harbor's management UI

2. **You need Harbor-specific features**
   - Image scanning (Trivy)
   - Replication policies
   - Webhook notifications
   - Audit logs

3. **You're already using Harbor**
   - For private image hosting
   - Want unified registry management
   - Don't mind updating image references

4. **You need multi-registry caching**
   - Cache from Docker Hub, GCR, Quay, etc.
   - Each registry in separate Harbor project
   - Centralized management

---

## Can You Use Both?

**Yes!** They serve different purposes and can coexist:

```
┌────────────────────────────────────────────────────┐
│                    inf51 节点                        │
├────────────────────────────────────────────────────┤
│                                                    │
│  ┌──────────────────┐      ┌─────────────────┐   │
│  │ Docker Hub Mirror│      │     Harbor      │   │
│  │   (registry:2)   │      │   Proxy Cache   │   │
│  ├──────────────────┤      ├─────────────────┤   │
│  │ Port: 5500       │      │ Port: 80        │   │
│  │ Usage: Automatic │      │ Usage: Explicit │   │
│  │                  │      │                 │   │
│  │ docker pull      │      │ docker pull     │   │
│  │   alpine:latest  │      │   harbor/...    │   │
│  └──────────────────┘      └─────────────────┘   │
│         ↓                         ↓               │
└─────────┼─────────────────────────┼───────────────┘
          │                         │
          ↓                         ↓
   General Docker usage     Organized caching,
   (transparent)            Harbor-managed projects
```

### Example Combined Usage

```bash
# Transparent mirror for general use
docker pull node:20-alpine  # Uses mirror on :5500

# Explicit Harbor proxy cache for organized projects
docker pull 192.168.1.51/docker-hub-cache/library/node:20-alpine

# Private images in Harbor
docker pull 192.168.1.51/infiniflow-ai/custom-app:latest
```

---

## Performance Comparison

### Docker Registry Mirror

**First pull:**
```bash
time docker pull alpine:latest
real  0m2.923s  # From Docker Hub (through proxy)
```

**Second pull (cached):**
```bash
time docker pull alpine:latest
real  0m1.039s  # From local cache
```

### Harbor Proxy Cache

**First pull:**
```bash
time docker pull 192.168.1.51/docker-hub-cache/library/alpine:latest
real  0m3.145s  # From Docker Hub
```

**Second pull (cached):**
```bash
time docker pull 192.168.1.51/docker-hub-cache/library/alpine:latest
real  0m1.078s  # From Harbor cache
```

**Performance is similar**, but Docker Registry Mirror is transparent!

---

## Troubleshooting

### Docker Registry Mirror Issues

**Problem: Mirror not working**
```bash
# Check if registry is running
ssh inf51 "docker ps | grep docker-hub-mirror"

# Check registry logs
ssh inf51 "docker logs docker-hub-mirror"

# Verify Docker daemon config
cat /etc/docker/daemon.json | grep registry-mirrors

# Test direct registry access
curl -I http://192.168.1.51:5500/v2/
```

**Problem: Mirror can't reach Docker Hub**
```bash
# Check proxy environment variables
ssh inf51 "docker exec docker-hub-mirror env | grep -i proxy"

# Test connectivity from registry container
ssh inf51 "docker exec docker-hub-mirror curl -I https://registry-1.docker.io/v2/"
```

### Harbor Proxy Cache Issues

**Problem: Registry unhealthy**
```bash
# Check Harbor proxy configuration
curl -s -u "admin:Harbor12345" \
  "http://192.168.1.51/api/v2.0/registries" | python3 -m json.tool

# Test connectivity from Harbor core
ssh inf51 "docker exec harbor-core curl -I -x http://192.168.1.29:7890 https://registry-1.docker.io/v2/"
```

**Problem: Manifest not found**
```bash
# Wrong: Missing "library/" namespace
docker pull 192.168.1.51/docker-hub-cache/nginx:latest

# Correct: Include "library/"
docker pull 192.168.1.51/docker-hub-cache/library/nginx:latest
```

### Containerd/Kubernetes Mirror Issues

**Problem: Kubernetes Pods still pull directly from Docker Hub**

**Symptoms:**
- Mirror logs show no activity
- Pods take long time to start (pulling from upstream)
- `kubectl describe pod` shows pulling from default registry

**Solutions:**

1. **Verify containerd config:**
```bash
# Check if config_path is set
sudo cat /etc/containerd/config.toml | grep config_path

# Should output:
# config_path = "/etc/containerd/certs.d"
```

2. **Verify hosts.toml exists and is correct:**
```bash
# Check directory structure
ls -la /etc/containerd/certs.d/docker.io/
# Should contain: hosts.toml

# Verify hosts.toml content
sudo cat /etc/containerd/certs.d/docker.io/hosts.toml
```

3. **Test with containerd directly (bypassing Kubernetes):**
```bash
# Remove any cached image
sudo ctr images rm docker.io/library/nginx:alpine

# Pull with containerd (should use mirror)
sudo ctr images pull docker.io/library/nginx:alpine

# Check mirror logs
ssh inf51 "docker logs docker-hub-mirror --tail 20"
```

4. **Verify mirror endpoint is accessible from Kubernetes nodes:**
```bash
# From each Kubernetes node
curl -I http://192.168.1.51:5500/v2/
# Should return: 401 Unauthorized (with Docker-Distribution-API-Version header)

# Test with specific image
curl -I http://192.168.1.51:5500/v2/library/nginx/manifests/alpine
# Should return: 401 Unauthorized
```

5. **Check containerd logs for errors:**
```bash
sudo journalctl -u containerd -n 50 --no-pager | grep -i "registry\|mirror\|docker.io"
```

**Problem: `override_path` not working**

Containerd versions before 1.6 may not support `override_path`. Use this alternative configuration:

```bash
sudo tee /etc/containerd/certs.d/docker.io/hosts.toml << 'EOF'
server = "http://192.168.1.51:5500"

[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
EOF
```

**Or configure directly in containerd main config** (`/etc/containerd/config.toml`):

```toml
[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"

  # Alternative: Direct mirror configuration
  [plugins."io.containerd.cri.v1.images".registry.mirrors]
    [plugins."io.containerd.cri.v1.images".registry.mirrors."docker.io"]
      endpoints = ["http://192.168.1.51:5500"]
```

**Restart containerd after config changes:**
```bash
sudo systemctl restart containerd
```

**Problem: Mirror works with Docker but not Kubernetes**

This is expected behavior! Docker and containerd use **different configurations**:

- **Docker**: Uses `/etc/docker/daemon.json` → `registry-mirrors`
- **Containerd/Kubernetes**: Uses `/etc/containerd/certs.d/*/hosts.toml`

You must configure **both separately**:

```bash
# Docker daemon config
sudo tee /etc/docker/daemon.json << 'EOF'
{
  "registry-mirrors": ["http://192.168.1.51:5500"],
  "insecure-registries": ["192.168.1.51:5500"]
}
EOF
sudo systemctl restart docker

# Containerd config (separate!)
sudo mkdir -p /etc/containerd/certs.d/docker.io
sudo tee /etc/containerd/certs.d/docker.io/hosts.toml << 'EOF'
server = "https://docker.io"
[host."http://192.168.1.51:5500"]
  capabilities = ["pull", "resolve"]
EOF
sudo systemctl restart containerd
```

---

## Production Deployment Example

### Multi-Node Kubernetes Cluster Configuration

**Scenario:** 4-node Kubernetes cluster (inf24, inf51, inf56, inf96) with Docker Hub mirror on inf51:5500.

**Deployment script (run from admin node):**
```bash
#!/bin/bash
MIRROR_HOST="192.168.1.51"
MIRROR_PORT="5500"

for node in inf24 inf51 inf56 inf96; do
  echo "=== Configuring $node ==="

  # Configure Docker daemon (for Docker CLI usage)
  ssh ${node} "sudo tee /etc/docker/daemon.json > /dev/null << 'EOF'
{
  \"registry-mirrors\": [\"http://${MIRROR_HOST}:${MIRROR_PORT}\"],
  \"insecure-registries\": [\"${MIRROR_HOST}:${MIRROR_PORT}\"]
}
EOF"

  # Configure containerd for docker.io (CORRECT v2.x config)
  ssh ${node} "sudo mkdir -p /etc/containerd/certs.d/docker.io"
  ssh ${node} "sudo tee /etc/containerd/certs.d/docker.io/hosts.toml > /dev/null << EOF
server = \"https://registry-1.docker.io\"

[host.\"https://registry-1.docker.io\"]
  capabilities = [\"pull\", \"resolve\"]

[host.\"http://${MIRROR_HOST}:${MIRROR_PORT}\"]
  capabilities = [\"pull\", \"resolve\"]
  override_path = true
EOF"

  # Configure containerd for registry-1.docker.io (identical config)
  ssh ${node} "sudo mkdir -p /etc/containerd/certs.d/registry-1.docker.io"
  ssh ${node} "sudo tee /etc/containerd/certs.d/registry-1.docker.io/hosts.toml > /dev/null << EOF
server = \"https://registry-1.docker.io\"

[host.\"https://registry-1.docker.io\"]
  capabilities = [\"pull\", \"resolve\"]

[host.\"http://${MIRROR_HOST}:${MIRROR_PORT}\"]
  capabilities = [\"pull\", \"resolve\"]
  override_path = true
EOF"

  # Ensure config_path is set in containerd (v2.x syntax)
  if ! ssh ${node} "grep -q 'io.containerd.cri.v1.images'.registry" /etc/containerd/config.toml; then
    ssh ${node} "sudo tee -a /etc/containerd/config.toml > /dev/null << 'EOF'

[plugins.\"io.containerd.cri.v1.images\".registry]
  config_path = \"/etc/containerd/certs.d\"
EOF"
  fi

  # Restart services
  ssh ${node} "sudo systemctl restart docker containerd"

  echo "✓ $node configured"
done
```

**Verification:**
```bash
# Test with Kubernetes Pod
kubectl run test-mirror --image=postgres:16-alpine --restart=Never --command -- postgres --version

# Check mirror logs
ssh inf51 "docker logs docker-hub-mirror | grep postgres"

# Monitor cache
ssh inf51 "check_registry_mirrors.sh"
```

**Expected result:** Pod starts successfully, mirror logs show postgres pull requests, cache reports postgres image stored.

---

## Monitoring Mirror Caches

### check_registry_mirrors.py Script

Universal monitoring script for registry v2 pull-through mirrors (Python 3). **Key features:** Auto-discovers all containers named `*-mirror` via Docker API, dynamically detects mount points (zero hardcoded paths), reports **actual blob sizes** (not metadata), detects incomplete/partial caches, multi-architecture support, and orphaned layers detection.

**Version:** 2.5 - Shows per-architecture cache status for multi-arch images (amd64, arm64, arm/v7, etc.)

**Usage:**
```bash
python3 check_registry_mirrors.py       # Quick summary
python3 check_registry_mirrors.py --all # Check all registry:2 containers
```

**What it reports:**
- Container status and port mappings
- Total storage usage (actual blob data, not metadata) and mount point location
- Cached images with tags and real sizes (e.g., `library/postgres:16-alpine: 101M`)
- **Incomplete/partial cache detection** (flags manifest-only or partially cached images)
- **Per-architecture breakdown** for multi-arch images (amd64, arm64, arm/v7, ppc64le, etc.)
- Orphaned layers detection with cleanup instructions
- Recent cache activity logs

**Example output:**
```
========================================
Registry Mirror Caches Report
========================================
[Docker Hub Mirror]
  Container: docker-hub-mirror
  Status: running
  Ports: 5500->5500/tcp
  Data: /data/docker-registry/data
  Cache Size: 251M (actual blob data)

  Cached Images (15 repos, 18 tags):
    ✓ library/redis:7-alpine: 30M (amd64 ★: 30M, 6 layers)
    ✓ library/postgres:16-alpine: 101M (amd64 ★: 101M, 12 layers)
    ✗ library/nginx:alpine: 45M (INCOMPLETE: amd64 ★: 45M, 8 layers, 1 missing)
      Architectures:
        ✓ amd64 ★: 45M (8 layers, 1 missing)
        ✓ arm64: 42M (8 layers, 1 missing)

[Orphaned Layers Check]
[docker-hub-mirror]
  ✓ No orphaned layers found (all 156 blobs are referenced)
```

**Multi-architecture display:**
- ✓ = All layers cached for this architecture
- ✗ = Some or all layers missing
- ★ = Current system architecture
- Shows layer count, total size, and missing layers per architecture
- Flags images as "INCOMPLETE" or "MANIFEST ONLY" when layers are missing

**Why sizes differ from `docker images`:**
- Script reports **actual blob storage** (layer data in `/blobs/sha256/`)
- `docker images` shows **virtual size** (sum of unique layers across all images)
- Registry mirrors may not cache all layers (on-demand caching)
- Multi-arch images cache varies by platform (pull amd64 doesn't cache arm64)

**Requirements:** Python 3.6+, Docker CLI, access to Docker daemon. Auto-detects any registry:2 container with name matching `*-mirror` pattern.

---

## Summary

| Feature | Docker Registry Mirror | Harbor Proxy Cache |
|---------|----------------------|-------------------|
| **Transparency** | ✅ Fully transparent | ❌ Requires explicit paths |
| **Docker Hub API** | ✅ 100% compatible | ❌ Harbor-specific API |
| **Setup complexity** | Simple (1 container) | Medium (Harbor + config) |
| **Management UI** | ❌ None | ✅ Full Harbor UI |
| **Image scanning** | ❌ No | ✅ Yes (Trivy) |
| **Multi-registry** | ✅ Yes (separate mirrors) | ✅ Yes (separate projects) |
| **Best for** | General use, automation | Organized projects, enterprise |

**Recommendation:** Use Docker Registry Mirror for transparent caching, Harbor Proxy Cache for organized management. **Both can coexist!**
