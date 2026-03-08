# Docker Compose Proxy Configuration Template

Template for configuring Harbor containers to use HTTP/HTTPS proxy.

## Which Services Need Proxy

Only these Harbor services need external network access:
- **core** - Authentication, API, token service
- **registry** - Pulling/pushing from upstream registries
- **registryctl** - Registry control API
- **jobservice** - Replication, scan, retention jobs

Services that DON'T need proxy:
- **log** - Internal logging only
- **portal** - Web UI (served locally)
- **db** - Internal database
- **redis** - Internal cache

## Template Configuration

Edit `/opt/harbor/docker-compose.yml`:

```yaml
services:
  core:
    image: goharbor/harbor-core:v2.12.4
    container_name: harbor-core
    env_file:
      - ./common/config/core/env
    restart: always
    # Add proxy environment variables
    environment:
      - HTTP_PROXY=http://192.168.1.29:7890
      - HTTPS_PROXY=http://192.168.1.29:7890
      - NO_PROXY=localhost,127.0.0.1,core,redis,postgresql,jobservice,portal,proxy,log,registry,registryctl
    # ... rest of core configuration

  registry:
    image: goharbor/registry-photon:v2.12.4
    container_name: registry
    restart: always
    # Add proxy environment variables
    environment:
      - HTTP_PROXY=http://192.168.1.29:7890
      - HTTPS_PROXY=http://192.168.1.29:7890
      - NO_PROXY=localhost,127.0.0.1,core,redis,postgresql,jobservice,portal,proxy,log,registryctl
    # ... rest of registry configuration

  registryctl:
    image: goharbor/harbor-registryctl:v2.12.4
    container_name: registryctl
    env_file:
      - ./common/config/registryctl/env
    restart: always
    # Add proxy environment variables
    environment:
      - HTTP_PROXY=http://192.168.1.29:7890
      - HTTPS_PROXY=http://192.168.1.29:7890
      - NO_PROXY=localhost,127.0.0.1,core,redis,postgresql,jobservice,portal,proxy,log,registry
    # ... rest of registryctl configuration

  jobservice:
    image: goharbor/harbor-jobservice:v2.12.4
    container_name: harbor-jobservice
    env_file:
      - ./common/config/jobservice/env
    restart: always
    # Add proxy environment variables
    environment:
      - HTTP_PROXY=http://192.168.1.29:7890
      - HTTPS_PROXY=http://192.168.1.29:7890
      - NO_PROXY=localhost,127.0.0.1,core,redis,postgresql,jobservice,portal,proxy,log,registry,registryctl
    # ... rest of jobservice configuration
```

## NO_PROXY Values Explained

**Local addresses:**
- `localhost` - Local loopback
- `127.0.0.1` - Local loopback IP

**Harbor service names:**
- `core` - Harbor core API
- `redis` - Redis cache
- `postgresql` - Database
- `jobservice` - Job service
- `portal` - Web portal
- `proxy` - Nginx proxy
- `log` - Log collector
- `registry` - Docker registry
- `registryctl` - Registry control

**Why include service names:**
- Prevents Harbor components from proxying internal traffic
- Avoids connection failures between Harbor services
- Reduces latency and load on proxy server

## Proxy URL Formats

### HTTP Proxy

```yaml
HTTP_PROXY=http://proxy.example.com:8080
```

### HTTPS Proxy

```yaml
HTTPS_PROXY=http://proxy.example.com:8080
```

### Proxy with Authentication

```yaml
HTTP_PROXY=http://username:password@proxy.example.com:8080
HTTPS_PROXY=http://username:password@proxy.example.com:8080
```

### SOCKS Proxy

```yaml
HTTP_PROXY=socks5://proxy.example.com:1080
HTTPS_PROXY=socks5://proxy.example.com:1080
```

## Applying Configuration

After editing docker-compose.yml:

```bash
cd /opt/harbor
sudo docker compose down
sudo docker compose up -d
```

## Verification

**Check proxy environment variables are set:**
```bash
docker exec harbor-core env | grep -i proxy
docker exec registry env | grep -i proxy
docker exec harbor-jobservice env | grep -i proxy
```

**Expected output:**
```
HTTP_PROXY=http://192.168.1.29:7890
HTTPS_PROXY=http://192.168.1.29:7890
NO_PROXY=localhost,127.0.0.1,core,redis,postgresql,jobservice,portal,proxy,log,registry,registryctl
```

**Test external connectivity from Harbor:**
```bash
# Test Docker Hub access
docker exec harbor-core curl -I https://registry-1.docker.io/v2/

# Test Google Container Registry
docker exec harbor-core curl -I https://gcr.io/v2/

# Test with proxy (should show proxy IP)
docker exec harbor-core curl https://ifconfig.me
```

**Test proxy cache functionality:**
```bash
# Add upstream registry via API
curl -X POST "http://192.168.1.51/api/v2.0/registries" \
  -u "admin:Harbor12345" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "docker-hub",
    "type": "docker-hub",
    "url": "https://registry-1.docker.io"
  }'

# Verify registry is healthy
curl -s -u "admin:Harbor12345" \
  "http://192.168.1.51/api/v2.0/registries" | \
  python3 -m json.tool
```

## Troubleshooting

### Proxy Not Working

**Symptom:** Harbor cannot access external registries

**Checks:**
1. Verify proxy is reachable:
   ```bash
   curl -x http://192.168.1.29:7890 https://registry-1.docker.io/v2/
   ```

2. Check proxy allows traffic from Harbor server IP

3. Verify no firewall blocks proxy port

### Internal Services Failing

**Symptom:** Harbor components cannot connect to each other

**Cause:** Missing service names in NO_PROXY

**Fix:** Add all Harbor service names to NO_PROXY

### Registry Health Check Failing

**Symptom:** Added upstream registry shows "unhealthy"

**Cause:** Harbor cannot reach upstream registry through proxy

**Fix:**
1. Test from Harbor core container:
   ```bash
   docker exec harbor-core curl -v https://registry-1.docker.io/v2/
   ```

2. Check proxy allows HTTPS to destination

3. Verify NO_PROXY doesn't block destination

### Slow Performance

**Cause:** All traffic routing through proxy unnecessarily

**Fix:**
1. Ensure NO_PROXY includes all local networks
2. Consider split DNS to bypass proxy for local domains

## Security Considerations

1. **Proxy credentials in docker-compose.yml** are visible in plain text
   - For production, use Docker secrets or external credential management

2. **Logging** - Proxy may log all traffic including URLs
   - Ensure sensitive data isn't exposed

3. **Certificate validation** - Proxy with TLS inspection may break Harbor
   - Add proxy CA to Harbor's trust store if using SSL inspection

## Complete Example

```yaml
services:
  log:
    # No proxy needed
    image: goharbor/harbor-log:v2.12.4
    container_name: harbor-log

  registry:
    image: goharbor/registry-photon:v2.12.4
    container_name: registry
    environment:
      - HTTP_PROXY=http://192.168.1.29:7890
      - HTTPS_PROXY=http://192.168.1.29:7890
      - NO_PROXY=localhost,127.0.0.1,core,redis,postgresql,jobservice,portal,proxy,log,registryctl

  registryctl:
    image: goharbor/harbor-registryctl:v2.12.4
    container_name: registryctl
    env_file:
      - ./common/config/registryctl/env
    environment:
      - HTTP_PROXY=http://192.168.1.29:7890
      - HTTPS_PROXY=http://192.168.1.29:7890
      - NO_PROXY=localhost,127.0.0.1,core,redis,postgresql,jobservice,portal,proxy,log,registry

  postgresql:
    # No proxy needed
    image: goharbor/harbor-db:v2.12.4
    container_name: harbor-db

  core:
    image: goharbor/harbor-core:v2.12.4
    container_name: harbor-core
    env_file:
      - ./common/config/core/env
    environment:
      - HTTP_PROXY=http://192.168.1.29:7890
      - HTTPS_PROXY=http://192.168.1.29:7890
      - NO_PROXY=localhost,127.0.0.1,core,redis,postgresql,jobservice,portal,proxy,log,registry,registryctl

  portal:
    # No proxy needed
    image: goharbor/harbor-portal:v2.12.4
    container_name: harbor-portal

  jobservice:
    image: goharbor/harbor-jobservice:v2.12.4
    container_name: harbor-jobservice
    env_file:
      - ./common/config/jobservice/env
    environment:
      - HTTP_PROXY=http://192.168.1.29:7890
      - HTTPS_PROXY=http://192.168.1.29:7890
      - NO_PROXY=localhost,127.0.0.1,core,redis,postgresql,jobservice,portal,proxy,log,registry,registryctl

  redis:
    # No proxy needed
    image: goharbor/redis-photon:v2.12.4
    container_name: redis

  proxy:
    # No proxy needed
    image: goharbor/nginx-photon:v2.12.4
    container_name: nginx
```
