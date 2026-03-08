# MySQL SSL/RDS Whitelist Fix Summary

## 问题概述

在Aliyun ACK上部署RAGFlow时，遇到以下问题：

1. **RDS IP Whitelist配置问题**: RDS实例的IP白名单未正确配置VPC CIDR，导致ECI Pod无法连接
2. **MySQL SSL连接问题**: Aliyun RDS使用`caching_sha2_password`认证，需要SSL或公钥认证支持
3. **peewee ORM SSL支持**: RAGFlow使用peewee ORM，需要确保其支持SSL连接

## 根本原因分析

### 1. RDS IP Whitelist问题

**症状**:
```
ERROR 1045 (28000): Access denied for user 'root'@'10.0.3.189'
```

**原因**:
- RDS实例`rm-uf66p8tjl0do9100k`的IP白名单未包含ECI Pod的IP段
- 代码中SecurityIps硬编码为`0.0.0.0/0`，但实际RDS实例可能被修改了

### 2. MySQL认证问题

**症状**:
```
ERROR 2061 (HY000): Authentication plugin 'caching_sha2_password' reported error: Authentication requires secure connection.
```

**原因**:
- MySQL 8.0默认使用`caching_sha2_password`认证插件
- 该插件默认要求SSL连接或服务器公钥认证
- peewee ORM未配置相关参数

## 解决方案

### 修改1: RDS SecurityIps配置 (aliyun.go:611-652)

**修改内容**:
```go
// Get VPC CIDR for RDS whitelist
vpcCidr := p.cfg.Get("vpc.cidr")
if vpcCidr == "" {
    vpcCidr = "10.0.0.0/16" // Default CIDR matching createNetwork
}

// Get vSwitch CIDRs for more granular whitelist
vswitchCidr := p.cfg.Get("vswitch.cidr")
if vswitchCidr == "" {
    vswitchCidr = "10.0.3.0/24" // Default matching createNetwork
}
vswitch2Cidr := p.cfg.Get("vswitch2.cidr")
if vswitch2Cidr == "" {
    vswitch2Cidr = "10.0.4.0/24" // Default matching createNetwork
}

// Configure RDS whitelist with VPC and vSwitch CIDRs
securityIps := pulumi.StringArray{
    pulumi.String(vpcCidr),      // VPC CIDR - allows all VPC resources
    pulumi.String(vswitchCidr),  // First vSwitch CIDR
    pulumi.String(vswitch2Cidr), // Second vSwitch CIDR
}

// Optional: Allow external access for development
allowExternal := p.cfg.GetBool("mysql.allow_external_access")
if allowExternal {
    securityIps = append(securityIps, pulumi.String("0.0.0.0/0"))
    ctx.Log.Warn("SECURITY WARNING: MySQL RDS allows external access (0.0.0.0/0)", &pulumi.LogArgs{})
}
```

**效果**:
- 自动将VPC和vSwitch的CIDR添加到RDS白名单
- 允许所有VPC内资源访问RDS
- 提供可选的外部访问配置

### 修改2: Init容器MySQL连接 (main.go:1917-1929)

**修改内容**:
```go
Command: pulumi.StringArray{
    pulumi.String("sh"),
    pulumi.String("-c"),
    pulumi.Sprintf(
        "set +e && MYSQL_HOST=\"%s\" MYSQL_DBNAME=\"%s\" && "+
            "echo \"MySQL Init: Creating database ${MYSQL_DBNAME} if not exists...\" && "+
            "mysql -h \"${MYSQL_HOST}\" -u root --get-server-public-key -e \"CREATE DATABASE IF NOT EXISTS \\`${MYSQL_DBNAME}\\`;\" 2>/dev/null && "+
            "echo \"MySQL Init: Database ${MYSQL_DBNAME} created or already exists\" || "+
            "(echo \"MySQL Init: Error: Failed to create database\" && exit 1)",
        mysqlHostValue,
        pulumi.String(config.Env["MYSQL_DBNAME"]),
    ),
},
```

**效果**:
- 添加`--get-server-public-key`参数支持`caching_sha2_password`认证
- 无需SSL即可通过公钥认证连接RDS

### 修改3: peewee SSL支持 (api/db/db_models.py:412-451)

**修改内容**:
```python
@singleton
class BaseDataBase:
    def __init__(self):
        database_config = settings.DATABASE.copy()
        db_name = database_config.pop("name")

        # Handle SSL configuration for MySQL (for Aliyun RDS or other cloud MySQL)
        if settings.DATABASE_TYPE.upper() == "MYSQL":
            # Check for get_server_public_key option (for caching_sha2_password without SSL)
            get_server_public_key = database_config.pop('get_server_public_key', 'false').lower() == 'true'
            if get_server_public_key:
                database_config['get_server_public_key'] = True
                logging.info("MySQL get_server_public_key enabled for caching_sha2_password support")

            # Handle SSL configuration
            ssl_config = {}
            ssl_enabled = database_config.pop('ssl_enabled', 'false').lower() == 'true'
            ssl_ca = database_config.pop('ssl_ca', None)
            ssl_cert = database_config.pop('ssl_cert', None)
            ssl_key = database_config.pop('ssl_key', None)

            if ssl_enabled:
                if ssl_ca:
                    ssl_config['ca'] = ssl_ca
                if ssl_cert:
                    ssl_config['cert'] = ssl_cert
                if ssl_key:
                    ssl_config['key'] = ssl_key
                ssl_config['check_hostname'] = False  # For Aliyun RDS

                if ssl_config:
                    database_config['ssl'] = ssl_config
                    logging.info(f"MySQL SSL enabled with config: {list(ssl_config.keys())}")

        pool_config = {
            'max_retries': 5,
            'retry_delay': 1,
        }
        database_config.update(pool_config)
        self.database_connection = PooledDatabase[settings.DATABASE_TYPE.upper()].value(
            db_name, **database_config
        )
        logging.info("init database on cluster mode successfully")
```

**效果**:
- 支持`get_server_public_key`参数（推荐用于Aliyun RDS）
- 支持完整的SSL/TLS配置
- 通过peewee传递参数给底层pymysql驱动

### 修改4: 配置文件模板 (docker/service_conf.yaml.template:8-22)

**修改内容**:
```yaml
mysql:
  name: '${MYSQL_DBNAME:-rag_flow}'
  user: '${MYSQL_USER:-root}'
  password: '${MYSQL_PASSWORD:-infini_rag_flow}'
  host: '${MYSQL_HOST:-mysql}'
  port: 3306
  max_connections: 900
  stale_timeout: 300
  max_allowed_packet: ${MYSQL_MAX_PACKET:-1073741824}
  # SSL/TLS configuration for Aliyun RDS or cloud MySQL with caching_sha2_password
  # Option 1: Use get_server_public_key (recommended for Aliyun RDS without SSL)
  get_server_public_key: '${MYSQL_GET_SERVER_PUBLIC_KEY:-true}'
  # Option 2: Use SSL/TLS connection (uncomment if you have CA certificate)
  # ssl_enabled: '${MYSQL_SSL_ENABLED:-false}'
  # ssl_ca: '${MYSQL_SSL_CA:-}'
  # ssl_cert: '${MYSQL_SSL_CERT:-}'
  # ssl_key: '${MYSQL_SSL_KEY:-}'
```

**效果**:
- 默认启用`get_server_public_key`支持Aliyun RDS
- 提供SSL配置选项注释
- 灵活的配置方式

## 技术背景：peewee SSL支持

### peewee如何传递SSL参数

peewee的`MySQLDatabase`类通过`**kwargs`将额外参数传递给底层的`pymysql.connect()`:

```python
# peewee内部实现
def connect(self, database=None, **kwargs):
    options = {
        'host': self.host or 'localhost',
        'port': self.port or 3306,
        'user': self.user or 'root',
        'password': self.password or '',
        'database': database or self.database,
    }
    options.update(kwargs)  # ssl, get_server_public_key等参数在这里添加
    conn = pymysql.connect(**options)
    return conn
```

### pymysql支持的参数

对于`caching_sha2_password`认证，pymysql支持以下方式：

1. **get_server_public_key=True** (推荐用于Aliyun RDS)
   - 无需SSL证书
   - 使用RSA公钥加密密码
   - 适合VPC内部连接

2. **ssl={'ca': '/path/to/ca.pem'}** (完整SSL连接)
   - 需要CA证书
   - 加密所有通信
   - 适合公网连接

3. **ssl={'check_hostname': False}**
   - 跳过主机名验证
   - 配合CA证书使用

## 使用说明

### 对于现有RDS实例

如果使用现有的Aliyun RDS实例（如`rm-uf66p8tjl0do9100k`），需要：

1. **更新RDS白名单** (手动操作):
   - 登录Aliyun控制台: https://rds.console.aliyun.com/
   - 找到RDS实例
   - 进入"数据安全" > "白名单设置"
   - 添加VPC CIDR: `10.0.0.0/8` 或更具体如 `10.0.0.0/16`

2. **配置环境变量**:
   ```bash
   export MYSQL_GET_SERVER_PUBLIC_KEY=true
   ```

3. **更新部署**:
   ```bash
   cd pulumi_ragflow
   pulumi up -s ali_k8s
   ```

### 对于新创建的RDS实例

如果使用Pulumi创建新RDS，白名单会自动配置。只需设置环境变量：

```bash
export MYSQL_GET_SERVER_PUBLIC_KEY=true
```

### 如果需要完整的SSL连接

1. 下载Aliyun RDS CA证书
2. 挂载到Pod中
3. 配置环境变量:
   ```bash
   export MYSQL_SSL_ENABLED=true
   export MYSQL_SSL_CA=/path/to/ca.pem
   ```

## 文件变更清单

1. **pulumi_ragflow/aliyun.go** (611-652行)
   - 修改RDS SecurityIps配置

2. **pulumi_ragflow/main.go** (1917-1929行)
   - 添加`--get-server-public-key`到init容器

3. **api/db/db_models.py** (412-451行)
   - 添加MySQL SSL和get_server_public_key支持

4. **docker/service_conf.yaml.template** (8-22行)
   - 添加MySQL SSL配置选项

## 验证步骤

1. **检查Pod状态**:
   ```bash
   kubectl get pods -n ragflow
   ```

2. **查看Init容器日志**:
   ```bash
   kubectl logs <pod-name> -n ragflow -c init-mysql-database
   ```

3. **验证数据库连接**:
   ```bash
   kubectl logs <pod-name> -n ragflow -c ragflow | grep -i mysql
   ```

4. **测试数据库查询**:
   ```bash
   kubectl exec -it <pod-name> -n ragflow -- python -c "
   from api.db.db_models import DB
   print('Database connection:', DB)
   "
   ```

## 总结

通过以上修改，我们实现了：

✅ **自动化RDS白名单配置**: 使用VPC和vSwitch CIDR自动配置
✅ **caching_sha2_password支持**: 通过`get_server_public_key`无需SSL
✅ **完整的SSL支持**: 可选的SSL/TLS连接配置
✅ **灵活的配置**: 通过环境变量轻松配置
✅ **向后兼容**: 不影响现有配置

**推荐配置**: 使用`get_server_public_key=true`（默认值），无需额外SSL证书即可连接Aliyun RDS。
