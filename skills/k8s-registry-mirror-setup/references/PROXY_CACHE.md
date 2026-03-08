# Harbor Proxy Cache Configuration

Complete guide for configuring Harbor Proxy Cache to cache upstream registry images.

## Understanding Proxy Cache

### What is Proxy Cache?

Proxy Cache allows Harbor to act as a caching proxy for upstream registries (like Docker Hub, GCR, etc.). When you pull an image through Harbor's Proxy Cache:

1. **First pull**: Harbor fetches the image from upstream registry, caches it locally, and serves it to you
2. **Subsequent pulls**: Harbor serves the cached image directly (much faster, no external bandwidth)

### Key Concepts

**Registries (Endpoints)**:
- Located in: Administration → Registries
- Purpose: Define connections to external registries
- Used by: Replication and Proxy Cache features

**Proxy Cache Project**:
- A special Harbor project configured with proxy cache enabled
- Pulls from upstream registry on-demand
- Caches images locally

## Configuration Steps

### Step 1: Create Registry Endpoint

Create an endpoint to the upstream registry you want to cache.

**Via Web UI:**
1. Go to: Administration → Registries
2. Click: "New Registry"
3. Fill in:
   - **Provider**: Select type (e.g., "Docker Hub")
   - **Name**: e.g., "dockerhub-proxy"
   - **Endpoint URL**: e.g., "https://registry-1.docker.io"
   - **Authentication**: (Optional) Add credentials if needed
4. Click: "OK"

**Via API:**
```bash
curl -X POST "http://192.168.1.51/api/v2.0/registries" \
  -u "admin:Harbor12345" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "dockerhub-proxy",
    "type": "docker-hub",
    "url": "https://registry-1.docker.io",
    "description": "Docker Hub Proxy Cache"
  }'
```

**Verify registry:**
```bash
curl -s -u "admin:Harbor12345" \
  "http://192.168.1.51/api/v2.0/registries" | \
  python3 -m json.tool
```

**Expected response:**
```json
[
  {
    "id": 1,
    "name": "dockerhub-proxy",
    "type": "docker-hub",
    "url": "https://registry-1.docker.io",
    "status": "healthy"
  }
]
```

**Important:** Status must be "healthy". If "unhealthy", Harbor cannot reach the upstream registry.

### Step 2: Create Proxy Cache Project

Create a project and enable Proxy Cache for it.

**Via Web UI:**
1. Go to: Projects
2. Click: "New Project"
3. Fill in:
   - **Project Name**: e.g., "docker-hub-cache"
   - **Public**: Check if you want public access
4. **Crucial Step**: Enable "Proxy Cache" toggle
5. **Select Registry**: Choose "dockerhub-proxy" (from Step 1)
6. Click: "OK"

**Via API:**
```bash
# 1. Create project
curl -X POST "http://192.168.1.51/api/v2.0/projects" \
  -u "admin:Harbor12345" \
  -H "Content-Type: application/json" \
  -d '{
    "project_name": "docker-hub-cache",
    "public": true,
    "metadata": {
      "public": "true"
    }
  }'

# 2. Get project ID
PROJECT_ID=$(curl -s -u "admin:Harbor12345" \
  "http://192.168.1.51/api/v2.0/projects?name=docker-hub-cache" | \
  python3 -c "import sys, json; print(json.load(sys.stdin)[0]['project_id'])")

# 3. Get registry ID
REGISTRY_ID=$(curl -s -u "admin:Harbor12345" \
  "http://192.168.1.51/api/v2.0/registries?name=dockerhub-proxy" | \
  python3 -c "import sys, json; print(json.load(sys.stdin)[0]['id'])")

# 4. Configure proxy cache (UPDATE project with registry)
curl -X PUT "http://192.168.1.51/api/v2.0/projects/$PROJECT_ID" \
  -u "admin:Harbor12345" \
  -H "Content-Type: application/json" \
  -d "{
    \"registry_id\": $REGISTRY_ID
  }"
```

**Note:** The exact API for configuring proxy cache may vary by Harbor version. Web UI is more reliable.

## Using Proxy Cache

### Pulling Images Through Proxy Cache

Once configured, pull images using Harbor's proxy cache project:

**Syntax:**
```bash
# Format: harbor-address/proxy-cache-project/upstream-image:tag
docker pull 192.168.1.51/docker-hub-cache/library/nginx:latest
```

**Examples:**
```bash
# Docker Hub official images (library namespace)
docker pull 192.168.1.51/docker-hub-cache/library/ubuntu:22.04
docker pull 192.168.1.51/docker-hub-cache/library/nginx:alpine

# Docker Hub user images
docker pull 192.168.1.51/docker-hub-cache/nginx/nginx:latest
docker pull 192.168.1.51/docker-hub-cache/python:3.12-slim
```

**Important:** Docker Hub official images are under the `library/` namespace.

### How It Works

**First pull:**
```bash
docker pull 192.168.1.51/docker-hub-cache/library/nginx:latest
# Harbor checks cache → not found
# Harbor fetches from Docker Hub → caches it
# Harbor serves to client
```

**Second pull:**
```bash
docker pull 192.168.1.51/docker-hub-cache/library/nginx:latest
# Harbor checks cache → found!
# Harbor serves cached copy (fast!)
```

### Using in Kubernetes

Update your Kubernetes manifests to use proxy cache:

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: nginx
spec:
  containers:
  - name: nginx
    # Original: image: nginx:latest
    # Proxy cache: image: 192.168.1.51/docker-hub-cache/library/nginx:latest
    image: 192.168.1.51/docker-hub-cache/library/nginx:latest
```

## Troubleshooting

### Registry Shows "Unhealthy"

**Symptom:** Cannot add registry, shows "registry is unhealthy"

**Causes:**
1. Harbor cannot reach upstream registry
2. Proxy not configured correctly
3. Network/firewall blocking access
4. Upstream registry requires authentication

**Solutions:**
1. Test connectivity from Harbor server:
   ```bash
   docker exec harbor-core curl -I https://registry-1.docker.io/v2/
   ```

2. Check proxy environment variables:
   ```bash
   docker exec harbor-core env | grep -i proxy
   ```

3. Verify proxy allows HTTPS traffic:
   ```bash
   curl -x http://proxy-server:port https://registry-1.docker.io/v2/
   ```

### "Manifest Not Found" Error

**Symptom:** Pulling image returns "manifest not found"

**Cause:** Using wrong namespace for Docker Hub official images

**Solution:** Add `library/` namespace:
```bash
# Wrong
docker pull 192.168.1.51/docker-hub-cache/nginx:latest

# Correct
docker pull 192.168.1.51/docker-hub-cache/library/nginx:latest
```

### Proxy Cache Not Caching

**Symptom:** Every pull is slow, seems to re-fetch from upstream

**Checks:**
1. Verify proxy cache is enabled on project:
   ```bash
   curl -s -u "admin:Harbor12345" \
     "http://192.168.1.51/api/v2.0/projects?name=docker-hub-cache" | \
     python3 -m json.tool | grep registry_id
   ```

2. Check Harbor logs for errors:
   ```bash
   ssh inf51 "sudo docker logs harbor-core --tail 50 | grep -i cache"
   ```

## Advanced Configuration

### Multiple Upstream Registries

Create separate proxy cache projects for different registries:

```bash
# Docker Hub
Project: docker-hub-cache
Registry: dockerhub-proxy (https://registry-1.docker.io)

# GCR (Google Container Registry)
Project: gcr-cache
Registry: gcr-proxy (https://gcr.io)

# Quay.io
Project: quay-cache
Registry: quay-proxy (https://quay.io)
```

### Authentication with Upstream Registry

If upstream registry requires authentication:

**Via API:**
```bash
curl -X POST "http://192.168.1.51/api/v2.0/registries" \
  -u "admin:Harbor12345" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "private-registry",
    "type": "docker-registry",
    "url": "https://private-registry.com",
    "credential": {
      "type": "basic",
      "username": "your-username",
      "password": "your-password",
      "access_key": "",
      "secret_key": ""
    }
  }'
```

### Cache Expiration and Cleanup

Harbor maintains cached images based on project policies. To manage cache:

1. Set up retention policies in project settings
2. Schedule garbage collection to clean up unused layers
3. Monitor storage usage

**Run garbage collection:**
Via Web UI: Administration → Garbage Collection

Via API (varies by version):
```bash
curl -X POST "http://192.168.1.51/api/v2.0/system/gc/schedule" \
  -u "admin:Harbor12345" \
  -H "Content-Type: application/json" \
  -d '{
    "schedule": {
      "type": "Manual"
    }
  }'
```

## Best Practices

1. **Use meaningful names**: Name registry endpoints clearly (e.g., "dockerhub-proxy", "gcr-proxy")

2. **Monitor storage**: Proxy cache can consume significant disk space
   - Set retention policies
   - Run garbage collection regularly
   - Monitor project storage quotas

3. **Public vs Private**: Make proxy cache projects public to avoid authentication overhead

4. **Health checks**: Regularly verify registry endpoints are healthy

5. **Fallback strategy**: If Harbor is down, clients can fallback to pulling directly from upstream (configure in containerd/CRI-O)

6. **Network bandwidth**: Proxy cache is most beneficial when:
   - Multiple nodes pull same images
   - Network to upstream is slow/expensive
   - Air-gapped or restricted networks

## Comparison: Proxy Cache vs Replication

| Feature | Proxy Cache | Replication |
|---------|-------------|-------------|
| **Trigger** | On-demand (when image is pulled) | Scheduled/Manual |
| **Which images** | Any image from upstream | Pre-selected images |
| **Storage** | Only pulled images | All replicated images |
| **Bandwidth** | Pull only what's needed | May replicate unused images |
| **Latency** | First pull: slow, Subsequent: fast | Always fast (pre-cached) |
| **Use case** | General purpose, unpredictable image usage | Critical images, known in advance |

**Choose Proxy Cache when:**
- You need flexibility to pull any image
- Storage is limited
- Image usage is unpredictable

**Choose Replication when:**
- You have specific critical images
- You need guaranteed availability
- You can pre-plan which images are needed
