# Harbor Configuration Reference

Complete reference for `/opt/harbor/harbor.yml` configuration file.

## Critical Settings

### Hostname Configuration

**Most important setting** - determines what URL Harbor returns in WWW-Authenticate headers:

```yaml
# Use IP address or resolvable FQDN
hostname: 192.168.1.51

# AVOID: hostname that only resolves locally (e.g., inf51)
# This causes 503 errors when clients try to access token endpoint
```

**Impact of wrong hostname:**
- Token endpoint realm set to unreachable hostname
- Clients get 503 errors when fetching tokens
- Kubernetes pods fail with ImagePullBackOff

### HTTP Configuration

```yaml
http:
  port: 80
```

**Note:** Harbor will deprecate HTTP protocol in future versions. Consider upgrading to HTTPS for production.

### HTTPS Configuration (IMPORTANT - Known Bug)

**⚠️ CRITICAL: HTTP-only Login Bug in Harbor 2.12.3+**

**Bug Description:**
- In Harbor 2.12.2, you could comment out HTTPS configuration and use HTTP-only access successfully
- Starting from Harbor 2.12.3, commenting out HTTPS section causes login failures even with correct credentials (admin/Harbor12345)
- This was reportedly fixed in 2.12.4, but users report the issue persists in 2.14.1

**Affected Versions:**
- Harbor 2.12.3 - Broken (HTTP login fails with "Username or password incorrect")
- Harbor 2.12.4 - Supposedly fixed but may still have issues
- Harbor 2.14.1 - Issue still reported by users

**GitHub Issue:** [Harbor Issue #22010](https://github.com/goharbor/harbor/issues/22010)

**Workarounds:**

1. **Keep HTTPS enabled** (Recommended):
   ```yaml
   https:
     port: 443
     certificate: /your/certificate/path
     private_key: /your/private/key/path
   ```

2. **Use older version** (2.12.2) if HTTP-only is absolutely required

3. **Generate self-signed certificates** for HTTP-only deployments:
   ```bash
   # Generate self-signed cert
   openssl req -newkey rsa:4096 -nodes -sha256 -keyout ca.key -x509 -days 365 -out ca.crt
   openssl req -newkey rsa:4096 -nodes -sha256 -keyout tls.key -out tls.csr
   openssl x509 -req -days 365 -in tls.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out tls.crt

   # Use in harbor.yml
   https:
     port: 443
     certificate: /path/to/tls.crt
     private_key: /path/to/tls.key
   ```

**Testing the Bug:**
If you're experiencing HTTP login issues:
1. Verify Harbor version: `docker exec harbor-core cat /harbor/harbor.yml | grep version`
2. Try logging in via HTTPS even if you configured HTTP-only
3. Check if HTTPS section is commented out - if yes, this is likely the bug

## Proxy Settings (Environment Variables)

Proxy is NOT configured in harbor.yml. Add directly to docker-compose.yml instead.

See [DOCKER_COMPOSE_PROXY.md](DOCKER_COMPOSE_PROXY.md) for proxy configuration template.

## Full Example Configuration

```yaml
# Harbor configuration file
#

# The IP address or hostname to access admin UI and registry service.
# DO NOT use localhost or 127.0.0.1, because Harbor needs to be accessible by external clients.
hostname: 192.168.1.51

# http related config
http:
  # port for http, default is 80. If https enabled, this port will redirect to https port
  port: 80

# https related config
#https:
  # https port for harbor, default is 443
  #  port: 443
  # The path of cert and key files for nginx
  #  certificate: /your/certificate/path
  #  private_key: /your/private/key/path

# # Uncomment following will enable tls communication between all harbor components
# internal_tls:
  # # set enabled to true means internal tls is enabled
  # enabled: true
  # # put your cert and key files under directory: /data/harbor/ssl/
  # # change dir only if you understood what you did
  # dir: /data/harbor/ssl

# Uncomment external_url if you want to use external proxy. And when external_url is enabled,
# the hostname will not be used.
# external_url: https://reg.mydomain.com:8433

# The initial password of Harbor admin
# It only works in first time to install harbor
# Change It after login
admin_password: Harbor12345

# Harbor DB configuration
database:
  # The password for the root user of Harbor DB. Change this before any production use.
  password: root123
  # The maximum number of connections in the idle connection pool. If it <=0, no idle connections are retained.
  max_idle_conns: 100
  # The maximum number of open connections to the database. If it <= 0, then there is no limit on the number of open connections.
  max_open_conns: 900

# The default data volume
data_volume: /data

# Harbor Storage settings by default.
# Note that the storage backend of a registry must be "" if you want to use persistent storage for storing images
storage:
  # By default, Harbor stores images on your local filesystem.
  # For production, you should consider using cloud storage or a separate volume.
  type: filesystem
  parameters:
    rootlocation: /data

# Trivy configuration
# Trivy DB resides in the storage: https://github.com/aquasecurity/trivy/blob/main/docs/db/repo.md
trivy:
  # ignoreUnfixed The flag to display only fixed vulnerabilities
  ignore_unfixed: false
  # skipUpdate The flag to enable or disable Trivy DB downloads asynchronously
  # You need to enable Trivy DB download asynchronously in background to improve container image scanning performance.
  skip_update: false
  # The offline_scan prohibits Trivy from downloading DB from Internet.
  # This is used in air-gapped environments.
  offline_scan: false
  # This hook updates the Trivy DB from the specified path.
  # It's used for updating Trivy DB in a proxy environment or air-gapped environment.
  # The update script runs every 12 hours.
  # If Trivy cannot access Internet, the DB download will fail.
  # For more details: https://github.com/aquasecurity/trivy/blob/main/docs/db/repo.md#custom-air-gapped-http-server
  # update_github: "https://github.com/aquasecurity/trivy-db/releases/latest/download/trivy.db"
```

## Applying Configuration Changes

**After editing harbor.yml, ALWAYS run:**

```bash
cd /opt/harbor
sudo ./prepare          # Regenerate config files
sudo docker compose down
sudo docker compose up -d
```

**Why ./prepare is required:**
- Regenerates nginx.conf with correct hostname
- Updates core/app.conf with registry URL
- Reconfigures all service connections
- Without it, changes are silently ignored

## Common Configuration Mistakes

1. **Using local-only hostname**
   - `hostname: inf51` when inf51 only resolves on Harbor server
   - Fix: Use IP or resolvable FQDN

2. **Not running ./prepare**
   - Changes to harbor.yml not applied
   - Fix: Always run ./prepare before docker compose up -d

3. **Changing port without updating firewall**
   - Harbor starts but inaccessible
   - Fix: Ensure firewall allows new port

4. **Wrong data_volume permissions**
   - Harbor containers fail to start
   - Fix: Ensure /data directory has correct ownership
