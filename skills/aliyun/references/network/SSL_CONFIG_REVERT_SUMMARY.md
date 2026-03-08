# SSL配置撤销总结

## 背景

在设置RDS实例的`SslAction: "Close"`后，RDS不再强制SSL连接，因此可以撤销之前添加的SSL/`get_server_public_key`相关代码，恢复到最简单的配置。

## 已撤销的改动

### 1. ✅ api/db/db_models.py (412-459行)

**之前（复杂版本）**:
```python
# Handle SSL configuration for MySQL
if settings.DATABASE_TYPE.upper() == "MYSQL":
    get_server_public_key = database_config.pop('get_server_public_key', 'false').lower() == 'true'
    if get_server_public_key:
        database_config['get_server_public_key'] = True

    ssl_enabled = database_config.pop('ssl_enabled', 'false').lower() == 'true'
    if ssl_enabled:
        ssl_config = {'ca': ssl_ca, 'cert': ssl_cert, 'key': ssl_key}
        database_config['ssl'] = ssl_config
```

**之后（简单版本）**:
```python
@singleton
class BaseDataBase:
    def __init__(self):
        database_config = settings.DATABASE.copy()
        db_name = database_config.pop("name")

        pool_config = {'max_retries': 5, 'retry_delay': 1}
        database_config.update(pool_config)
        self.database_connection = PooledDatabase[settings.DATABASE_TYPE.upper()].value(
            db_name, **database_config
        )
```

### 2. ✅ pulumi_ragflow/main.go (1917-1929行)

**之前（带SSL参数）**:
```bash
mysql -h "${MYSQL_HOST}" -u root --get-server-public-key -e "CREATE DATABASE..."
```

**之后（简单版本）**:
```bash
mysql -h "${MYSQL_HOST}" -u root -e "CREATE DATABASE..."
```

### 3. ✅ docker/service_conf.yaml.template (8-24行)

**之前（带SSL配置注释）**:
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
  # SSL/TLS configuration for Aliyun RDS
  get_server_public_key: '${MYSQL_GET_SERVER_PUBLIC_KEY:-true}'
  # ssl_enabled: '${MYSQL_SSL_ENABLED:-false}'
  # ssl_ca: '${MYSQL_SSL_CA:-}'
```

**之后（简单版本）**:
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
```

## 保留的配置

### ✅ aliyun.go - RDS实例创建

```go
// SSL Configuration: Disable SSL enforcement
sslAction := pulumi.String("Close") // 禁用SSL加密
ctx.Log.Info("MySQL RDS SSL encryption disabled (SslAction=Close)...")

instance, err := rds.NewInstance(ctx, fmt.Sprintf("%s-ragflow-mysql", ctx.Stack()), &rds.InstanceArgs{
    // ...
    SslAction: sslAction, // ← 关键：在RDS实例级别禁用SSL
}, pulumi.Provider(p.aliCfg))
```

**这个配置保留**，因为它确保了RDS实例不强制SSL连接。

## 简化后的连接方式

### 现在的连接流程

```
客户端 (peewee/pymysql)
    ↓
普通MySQL连接 (无SSL参数)
    ↓
RDS实例 (SslAction: "Close")
    ↓
允许连接 (无SSL要求)
```

### MySQL认证

由于RDS设置了`SslAction: "Close"`：
- ✅ RDS不要求SSL连接
- ✅ 客户端可以使用最普通的方式连接
- ✅ peewee使用默认的pymysql连接方式
- ⚠️ 密码明文传输（仅在VPC内部可接受）

## 配置对比

| 配置项 | 之前（复杂） | 现在（简单） |
|--------|-------------|-------------|
| **RDS实例** | `SslAction: "Close"` | `SslAction: "Close"` ✅ |
| **客户端参数** | `get_server_public_key=true` | 无特殊参数 ✅ |
| **SSL证书** | 可选配置 | 不需要 ✅ |
| **代码复杂度** | ~50行SSL逻辑 | 0行 ✅ |
| **配置文件** | SSL相关配置 | 仅基础连接 ✅ |

## 安全考虑

### 当前配置的适用场景

✅ **适合**:
- VPC内部连接
- 开发/测试环境
- 私有网络部署
- 网络已隔离的环境

⚠️ **不适合**:
- 公网连接
- 高安全要求环境
- 跨VPC连接
- 生产环境（建议恢复SSL）

## 如何恢复SSL配置（如需要）

如果未来需要更高安全性，可以：

### 方案1: 使用get_server_public_key
```python
# db_models.py
database_config['get_server_public_key'] = True
```

### 方案2: 使用完整SSL
```python
# db_models.py
database_config['ssl'] = {
    'ca': '/path/to/aliyun-ca.pem',
    'check_hostname': False
}
```

### 方案3: RDS强制SSL
```go
// aliyun.go
sslAction := pulumi.String("Open") // 强制SSL
```

## 总结

通过设置`SslAction: "Close"`，实现了：

1. ✅ **代码简化**: 移除了所有SSL相关代码（~60行）
2. ✅ **配置简化**: 移除了SSL配置选项
3. ✅ **部署简化**: 无需证书管理
4. ✅ **功能正常**: RDS和客户端都能正常工作

**权衡**:
- 简化了配置和部署
- 牺牲了一些安全性（仅在VPC内部可接受）

**建议**:
- 当前配置适合VPC内部部署
- 如果需要公网访问或更高安全性，参考上述方案恢复SSL配置
