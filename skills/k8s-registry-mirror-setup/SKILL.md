---
name: k8s-registry-mirror-setup
description: Complete guide for Kubernetes registry mirrors including Harbor HTTP/HTTPS registries, Docker Hub transparent mirrors (registry:2 pull-through cache), Harbor proxy cache projects, containerd v2.x configuration, multi-registry mirror support (Docker Hub, Quay, GHCR, GCR), and kubectl debug registry issues. Covers registry mirror deployment, containerd hosts.toml configuration, troubleshooting 503/401/HTTPS errors, kubectl debug IPv6 timeouts, config_path vs mirrors conflicts, and automatic cache monitoring tools. Use when configuring containerd registry mirrors, troubleshooting image pull errors, or debugging kubectl debug pod failures.
---

# Kubernetes Registry Mirror Setup

Complete guide for Kubernetes registry mirrors, transparent Docker Hub caches, Harbor proxy configuration, and containerd v2.x setup.

## Quick Start

**For Harbor HTTP registry setup:**
1. Install Harbor with HTTP-only configuration
2. Set Harbor hostname to IP address (not hostname!)
3. Configure containerd to trust the registry
4. Test with Kubernetes Pod

**For Docker Hub Transparent Mirror (Recommended):**
1. Deploy standalone `registry:2` with pull-through cache
2. Configure Docker daemon `registry-mirrors` to point to it
3. Configure containerd with `hosts.toml` for Kubernetes
4. Pull images normally: `docker pull alpine:latest` (automatically cached!)
5. Monitor cache: `check_registry_mirrors.sh`

**For Harbor Proxy Cache (Organized caching):**
1. Create registry endpoint (Administration → Registries → New Registry)
2. Create project with Proxy Cache enabled
3. Pull images: `docker pull harbor/project/library/image:tag` (explicit path)
4. Images automatically cached on first pull

**CRITICAL:** See [DOCKER_HUB_MIRROR.md](references/DOCKER_HUB_MIRROR.md) for detailed comparison between Harbor Proxy Cache and transparent Docker Hub Mirror - they serve different purposes and are NOT interchangeable!

**For multi-registry transparent mirrors:**
- Docker Hub: Port 5500
- Quay.io: Port 5501
- GHCR: Port 5502
- GCR: Port 5503
- See [DOCKER_HUB_MIRROR.md](references/DOCKER_HUB_MIRROR.md) for complete multi-registry setup guide

## Critical Configuration Points

### Harbor Hostname (Most Common Issue)

**Problem:** Harbor returns `realm="http://hostname/service/token"` in WWW-Authenticate header, but clients cannot resolve or access the hostname, resulting in 503 errors.

**Solution:** Set Harbor `hostname` in `/opt/harbor/harbor.yml` to the IP address or FQDN that clients will use:

```yaml
hostname: 192.168.1.51  # Use IP, not hostname that only resolves locally
```

**After changing hostname:**
```bash
cd /opt/harbor
sudo ./prepare
sudo docker compose down
sudo docker compose up -d
```

**Verify fix:**
```bash
curl -I http://192.168.1.51/v2/ | grep -i www-authenticate
# Should return: realm="http://192.168.1.51/service/token"
# NOT: realm="http://inf51/service/token"
```

### Harbor Proxy Configuration

**When to use:** Harbor needs to access Docker Hub or other registries through a proxy.

**Configure services needing proxy** (`core`, `registry`, `registryctl`, `jobservice`):

Edit `/opt/harbor/docker-compose.yml` and add to each service:

```yaml
services:
  core:
    environment:
      - HTTP_PROXY=http://192.168.1.96:7890
      - HTTPS_PROXY=http://192.168.1.96:7890
      - NO_PROXY=localhost,127.0.0.1,core,redis,postgresql,jobservice,portal,proxy,log,registry,registryctl
```

**Restart Harbor:**
```bash
cd /opt/harbor
sudo docker compose down
sudo docker compose up -d
```

**Verify proxy is working:**
```bash
# From Harbor server
docker exec harbor-core env | grep -i proxy

# Test external connectivity
docker exec harbor-core curl -I https://registry-1.docker.io/v2/
```

### Containerd Configuration for HTTP Registries

**PROBLEM:** Kubernetes pods fail with `ImagePullBackOff` when pulling from HTTP Harbor registry. Error shows: `Head "https://192.168.1.51/v2/...": dial tcp 192.168.1.51:443: connect: connection refused`

**ROOT CAUSE:** Containerd defaults to HTTPS (port 443) for all registries, even when port 80 is specified in image reference. The protocol cannot be overridden via image name alone.

**SOLUTION:** Configure containerd on ALL Kubernetes nodes to use HTTP for the Harbor registry.

**Step 1: Create certificate directory (use hostname/IP WITHOUT port):**
```bash
# CORRECT: Use hostname/IP only, no port
sudo mkdir -p /etc/containerd/certs.d/192.168.1.51

# WRONG: Do NOT include port in directory name
# sudo mkdir -p /etc/containerd/certs.d/192.168.1.51:80  # ❌ DON'T DO THIS
```

**Step 2: Create hosts.toml with explicit HTTP and port:**
```bash
sudo tee /etc/containerd/certs.d/192.168.1.51/hosts.toml << 'EOF'
server = "http://192.168.1.51:80"

[host."http://192.168.1.51:80"]
  capabilities = ["pull", "resolve"]
EOF
```

**Key points:**
- Directory name: `192.168.1.51` (hostname/IP without port)
- Server field: `http://192.168.1.51:80` (explicit protocol + port)
- Port specification moves from directory name to server field

**Step 3: Update containerd main config** (`/etc/containerd/config.toml`):
```toml
[plugins."io.containerd.cri.v1.images".registry]
  config_path = "/etc/containerd/certs.d"
```

**Step 4: Restart containerd:**
```bash
sudo systemctl restart containerd
```

**Step 5: Apply to ALL Kubernetes nodes:**
```bash
# For multi-node clusters, configure all nodes
for node in node1 node2 node3 node4; do
  ssh $node "
    sudo mkdir -p /etc/containerd/certs.d/192.168.1.51
    sudo tee /etc/containerd/certs.d/192.168.1.51/hosts.toml << 'EOF'
server = \"http://192.168.1.51:80\"

[host.\"http://192.168.1.51:80\"]
  capabilities = [\"pull\", \"resolve\"]
EOF
    sudo systemctl restart containerd
  "
done
```

**Alternative: /etc/docker/certs.d (also works for Docker):**
```bash
sudo mkdir -p /etc/docker/certs.d/192.168.1.51
sudo tee /etc/docker/certs.d/192.168.1.51/hosts.toml << 'EOF'
server = "http://192.168.1.51:80"

[host."http://192.168.1.51:80"]
  capabilities = ["pull", "resolve"]
EOF
```

### Adding Registries to Harbor (Proxy Cache)

**Create project:**
```bash
curl -X POST "http://192.168.1.51/api/v2.0/projects" \
  -u "admin:Harbor12345" \
  -H "Content-Type: application/json" \
  -d '{
    "project_name": "docker-hub",
    "public": true
  }'
```

**Add upstream registry:**
```bash
curl -X POST "http://192.168.1.51/api/v2.0/registries" \
  -u "admin:Harbor12345" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "docker-hub",
    "type": "docker-hub",
    "url": "https://registry-1.docker.io",
    "description": "Docker Hub Proxy Cache"
  }'
```

**Verify registry is healthy:**
```bash
curl -s -u "admin:Harbor12345" \
  "http://192.168.1.51/api/v2.0/registries" | \
  python3 -m json.tool
```

## Troubleshooting

### 503 Service Unavailable on Token Request

**Symptom:** `failed to fetch anonymous token: unexpected status from GET request to http://hostname/service/token: 503 Service Unavailable`

**Root causes:**
1. Harbor hostname set to unresolvable hostname
2. DNS resolves hostname to wrong IP (IPv6, Docker networks)
3. Hosts file missing or has wrong mapping

**Solutions:**
1. Set Harbor hostname to IP address (see Critical Configuration Points)
2. Add to `/etc/hosts`: `192.168.1.51 hostname`
3. Verify with: `curl http://hostname/service/token?scope=...`

### HTTPS Connection Refused (Most Common Issue)

**Symptom:**
```
Back-off pulling image "192.168.1.51/infiniflow-ai/ragflow_ent:latest":
ErrImagePull: failed to resolve image: failed to do request:
Head "https://192.168.1.51/v2/infiniflow-ai/ragflow_ent/manifests/latest":
dial tcp 192.168.1.51:443: connect: connection refused
```

**Root Cause:** Containerd defaults to HTTPS (port 443) even when:
- Registry is configured as HTTP-only in Harbor
- Port 80 is specified in image reference
- Harbor is listening on port 80 only

**Diagnosis:**
```bash
# Check pod events
kubectl describe pod <pod-name> -n <namespace> | grep -A 5 "Events:"

# Check exact error message
kubectl get pod <pod-name> -n <namespace> -o jsonpath='{.status.containerStatuses[0].state.waiting.message}'
```

**Solution:** Configure containerd to use HTTP (see "Containerd Configuration for HTTP Registries" section above)

**Verification:**
```bash
# 1. Verify hosts.toml exists on all nodes
ssh <node> "cat /etc/containerd/certs.d/192.168.1.51/hosts.toml"

# 2. Verify config_path is set in containerd config
ssh <node> "grep -A 2 'config_path' /etc/containerd/config.toml"

# 3. Delete failed pod and let it restart
kubectl delete pod <failed-pod-name> -n <namespace>

# 4. Watch new pod startup
kubectl get pods -n <namespace> -w
```

### "http: server gave HTTP response to HTTPS client"

**Symptom:** Pulling with explicit port (`192.168.1.51:80`) causes protocol mismatch

**Solution:** Don't specify port in image reference, use `192.168.1.51/image:tag` not `192.168.1.51:80/image:tag`

### ImagePullBackOff with Authentication

**Symptom:** Pod fails with `ImagePullBackOff` even with correct config

**Solutions:**
1. Create imagePullSecret:
```bash
kubectl create secret docker-registry harbor-registry \
  --docker-server=192.168.1.51 \
  --docker-username=admin \
  --docker-password=Harbor12345
```

2. Add to Pod spec:
```yaml
spec:
  imagePullSecrets:
  - name: harbor-registry
```

### Containerd Config Warnings

**Symptom:** `Ignoring unknown key in TOML for plugin` warnings for registry configs

**Solution:** Use correct config path for containerd v2.x:
- Old (deprecated): `[plugins."io.containerd.grpc.v1.cri".registry.configs]`
- New: `[plugins."io.containerd.cri.v1.images".registry]`

Or just use `config_path` and `hosts.toml` files (recommended approach).

## Verification Steps

**1. Verify Harbor is responding correctly:**
```bash
curl -I http://192.168.1.51/v2/
# Should return 401 with WWW-Authenticate header
curl -I http://192.168.1.51/v2/ | grep -i www-authenticate
# Check realm uses correct hostname/IP
```

**2. Verify token endpoint works:**
```bash
curl "http://192.168.1.51/service/token?scope=repository:project/image:pull&service=harbor-registry"
# Should return JSON with "token" field
```

**3. Test with containerd directly:**
```bash
sudo ctr images pull --plain-http 192.168.1.51/project/image:tag
```

**4. Test with Kubernetes Pod:**
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: test-registry
spec:
  containers:
  - name: test
    image: 192.168.1.51/project/image:tag
    command: ["echo", "Success"]
  restartPolicy: Never
```

```bash
kubectl apply -f test-pod.yaml
kubectl get pod test-registry
kubectl logs test-registry
```

## Common Pitfalls

1. **Using hostname instead of IP in Harbor config**
   - Sets wrong realm in WWW-Authenticate header
   - Clients cannot resolve or access token endpoint
   - **Fix:** Always use IP address or resolvable FQDN

2. **Containerd tries HTTPS instead of HTTP for Harbor registry**
   - Pods fail with `dial tcp 192.168.1.51:443: connect: connection refused`
   - Containerd defaults to HTTPS even for HTTP-only registries
   - **Fix:** Create `/etc/containerd/certs.d/<registry-host>/hosts.toml` with `server = "http://..."`
   - **CRITICAL:** Apply this configuration to ALL Kubernetes nodes, not just one

3. **Wrong directory name format in containerd certs.d**
   - Using port in directory name: `/etc/containerd/certs.d/192.168.1.51:80/` ❌
   - **Correct:** `/etc/containerd/certs.d/192.168.1.51/` (hostname/IP without port)
   - Port should be in `server` field inside hosts.toml, not in directory name

4. **Forgetting to run `./prepare` after changing harbor.yml**
   - Configuration changes not applied to containers
   - **Fix:** Always run `./prepare` before `docker compose up -d`

5. **Not restarting containerd after config changes**
   - New certificate configurations not loaded
   - **Fix:** Always `systemctl restart containerd` after changes on ALL nodes

6. **Using deprecated registry config syntax**
   - Config silently ignored by containerd v2.x
   - **Fix:** Use `config_path` and `hosts.toml` approach

7. **Proxy environment variables missing NO_PROXY**
   - Internal Harbor services try to use proxy
   - Causes connection failures between Harbor components
   - **Fix:** Include all Harbor service names in NO_PROXY

8. **Commenting out HTTPS in Harbor 2.12.3+**
   - Harbor 2.12.3 and later versions have a bug where commenting out HTTPS configuration causes login failures
   - Even correct credentials (admin/Harbor12345) fail with "Username or password incorrect"
   - Reportedly fixed in 2.12.4 but issue persists in 2.14.1
   - **Fix:** Keep HTTPS enabled with self-signed certificates if needed, or use Harbor 2.12.2 for HTTP-only
   - **See:** [HARBOR_YML.md](references/HARBOR_YML.md) for detailed workarounds

## Reference Files

See [HARBOR_YML.md](references/HARBOR_YML.md) for complete harbor.yml configuration options.

See [CONTAINERD_CONFIG.md](references/CONTAINERD_CONFIG.md) for containerd registry configuration examples.

See [DOCKER_COMPOSE_PROXY.md](references/DOCKER_COMPOSE_PROXY.md) for docker-compose.yml proxy configuration template.

See [PROXY_CACHE.md](references/PROXY_CACHE.md) for complete Harbor Proxy Cache configuration guide with API examples and best practices.

See [DOCKER_HUB_MIRROR.md](references/DOCKER_HUB_MIRROR.md) for **critical comparison** between Harbor Proxy Cache and standalone Docker Registry Mirror - explains why they are different and when to use each.

See [KUBELET_DEBUG_ISSUES.md](references/KUBELET_DEBUG_ISSUES.md) for **kubectl debug specific issues** with registry mirrors - covers IPv6 timeout errors, config_path vs mirrors conflicts, and HTTP-only registry TLS configuration requirements for debugging pods.
