# Aliyun RDS SSL配置研究总结

## 研究源码
`~/github.com/pulumi/pulumi-alicloud/sdk/go/alicloud/rds/instance.go`

## 关键发现

### SSL配置参数

在pulumi-alicloud provider中，找到了以下SSL相关配置参数（[instance.go:686](https://github.com/pulumi/pulumi-alicloud/blob/main/sdk/go/alicloud/rds/instance.go#L686)）：

| 参数 | 类型 | 说明 | 适用引擎 |
|------|------|------|----------|
| **SslAction** | `*string` | SSL操作：<br>- `Open`: 开启SSL加密<br>- `Close`: 关闭SSL加密<br>- `Update`: 更新SSL证书 | MySQL, PostgreSQL |
| CaType | `*string` | 服务器证书类型：<br>- `aliyun`: 云证书<br>- `custom`: 自定义证书 | MySQL (v1.231.0+), PostgreSQL |
| ClientCaEnabled | `*int` | 启用客户端CA公钥：<br>- `1`: 启用<br>- `0`: 禁用 | PostgreSQL only |
| ClientCrlEnabled | `*int` | 启用证书吊销列表(CRL) | PostgreSQL only |
| SslConnectionString | `*string` | 需要创建/更新证书的端点 | |
| SslStatus | `*string` | SSL状态（只读输出）：`Yes`/`No` | Output |

### 重要说明

从源码注释可知：

```go
// Actions performed on SSL functions. Valid values:
// `Open`: turn on SSL encryption;
// `Close`: turn off SSL encryption;
// `Update`: update SSL certificate.
// See more [engine and engineVersion limitation](https://www.alibabacloud.com/help/zh/doc-detail/26254.htm).
//
// > **NOTE:** The attribute `sslAction` will be ignored when setting
// > `instanceChargeType = "Serverless"` for SQLServer, PostgreSQL or MariaDB.
```

**关键限制**：
- ❌ Serverless实例不支持SslAction（SQLServer, PostgreSQL, MariaDB）
- ✅ MySQL（非Serverless）完全支持
- ✅ PostgreSQL和MariaDB需要非Serverless实例

## 在RAGFlow中的应用

### 修改代码 (aliyun.go:619-640)

```go
// SSL Configuration: Disable SSL enforcement
// SslAction: "Close" turns off SSL encryption for RDS
// This allows clients to connect without SSL using get_server_public_key for caching_sha2_password
sslAction := pulumi.String("Close") // Disable SSL at RDS instance level
ctx.Log.Info("MySQL RDS SSL encryption disabled (SslAction=Close). Clients can use get_server_public_key for authentication.", &pulumi.LogArgs{})

// Create RDS instance
instance, err := rds.NewInstance(ctx, fmt.Sprintf("%s-ragflow-mysql", ctx.Stack()), &rds.InstanceArgs{
    Engine:                pulumi.String(engine),
    EngineVersion:         pulumi.String(engineVersion),
    InstanceType:          pulumi.String(instanceClass),
    InstanceStorage:       pulumi.Int(storage),
    InstanceChargeType:    pulumi.String(mysqlPaymentType),
    DbInstanceStorageType: pulumi.String("cloud_ssd"),
    VswitchId:             vswitch.ID(),
    SecurityIps:           securityIps,
    SslAction:             sslAction, // ← 禁用SSL加密
}, pulumi.Provider(p.aliCfg))
```

## 完整的SSL配置方案

### 1. RDS实例级别（服务端）
- **配置位置**: aliyun.go (创建RDS时)
- **配置方式**: `SslAction: "Close"`
- **效果**: RDS实例不强制SSL连接
- **适用场景**: VPC内部连接，使用公钥认证

### 2. 客户端级别（应用）
已在以下位置实现：

#### a) Init容器 (main.go:1925)
```bash
mysql -h "${MYSQL_HOST}" -u root --get-server-public-key -e "..."
```

#### b) peewee ORM (api/db/db_models.py:418-433)
```python
get_server_public_key = database_config.pop('get_server_public_key', 'true')
if get_server_public_key:
    database_config['get_server_public_key'] = True
```

#### c) 配置文件 (service_conf.yaml.template:14)
```yaml
mysql:
  get_server_public_key: true  # 推荐配置
```

## SSL配置对比

| 配置方式 | SslAction | 客户端配置 | 优点 | 缺点 |
|---------|-----------|-----------|------|------|
| **方式1: 完全禁用SSL** | `Close` | 任何方式 | ✅ 灵活<br>✅ 无需证书 | ⚠️ 非SSL连接可能不安全 |
| **方式2: 公钥认证** | `Close` | `get_server_public_key=true` | ✅ 安全（密码加密）<br>✅ 无需证书 | 需要MySQL 8.0+ |
| **方式3: 强制SSL** | `Open` | `ssl={'ca': '...'}` | ✅ 最安全<br>✅ 完整加密 | ❌ 需要证书管理<br>❌ 配置复杂 |
| **方式4: 混合模式** | 不设置 | 客户端决定 | ✅ 灵活 | ⚠️ 取决于客户端 |

## 推荐配置（已实现）

### VPC内部连接（推荐）
```yaml
# RDS实例配置
SslAction: "Close"  # 允许非SSL连接

# 客户端配置
mysql:
  get_server_public_key: true  # 使用公钥认证
```

**优势**：
- ✅ 密码通过RSA公钥加密传输（安全）
- ✅ 无需SSL证书管理（简单）
- ✅ 适合VPC内部连接（性能好）

### 公网连接（安全要求高）
```yaml
# RDS实例配置
SslAction: "Open"  # 强制SSL

# 客户端配置
mysql:
  ssl_enabled: true
  ssl_ca: "/path/to/aliyun-ca.pem"
```

## Aliyun官方文档参考

- [SSL连接概述](https://www.alibabacloud.com/help/zh/doc-detail/26254.htm)
- [配置SSL加密](https://www.alibabacloud.com/help/zh/doc-detail/26256.htm)
- [caching_sha2_password支持](https://www.alibabacloud.com/help/zh/doc-detail/85281.htm)

## 总结

通过研究发现，pulumi-alicloud提供了`SslAction`参数来控制RDS的SSL行为：

1. ✅ **找到参数**: `SslAction` (Open/Close/Update)
2. ✅ **应用配置**: 在aliyun.go中添加`SslAction: "Close"`
3. ✅ **客户端支持**: 已实现get_server_public_key方式
4. ✅ **文档完善**: 创建配置说明和使用指南

**当前配置**：RDS实例禁用SSL强制，客户端使用公钥认证，兼顾安全性和易用性。
