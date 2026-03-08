# ACK Auto Mode (智能托管模式) 实现文档

**Date**: 2026-02-01
**Feature**: 阿里云 ACK 托管集群智能托管模式 (Auto Mode)

## 概述

为 Pulumi RAGFlow 项目添加了对阿里云 ACK 托管集群智能托管模式 (Auto Mode) 的支持：

- **AckProAuto**: ACK 托管集群 Pro版 + 智能托管模式

**重要**：Auto Mode (智能托管模式) **只支持 ACK 托管集群**，不支持 ASK Serverless 集群。

## 新增集群类型

### 完整的集群类型列表

| 集群类型 | 中文名称 | Profile | Cluster Spec | Auto Mode | Worker Nodes |
|---------|---------|---------|--------------|-----------|--------------|
| AckBasic | ACK 托管集群基础版 | Default | ack.standard | ❌ | ✅ 需要 |
| AckPro | ACK 托管集群Pro版 | Default | ack.pro.small | ❌ | ✅ 需要 |
| **AckProAuto** | ACK 托管集群Pro版 (智能托管) | Default | ack.pro.small | ✅ 启用 | ✅ 需要 |
| AskBasic | ACK Serverless集群基础版 | Serverless | ack.standard | ❌ | ❌ 不需要 |
| AskPro | ACK Serverless集群Pro版 | Serverless | ack.pro.small | ❌ | ❌ 不需要 |

### 什么是智能托管模式 (Auto Mode)?

阿里云 ACK 智能托管模式提供以下能力：

1. **智能运维**
   - 自动故障恢复
   - 自动节点修复
   - 自动健康检查

2. **成本优化**
   - 按需自动扩缩容
   - 资源利用率优化
   - 智能调度策略

3. **简化管理**
   - 减少运维负担
   - 自动化日常维护
   - 统一监控告警

4. **版本自动管理**
   - Kubernetes 版本由阿里云自动管理
   - 自动升级到最新稳定版本
   - 用户指定的 `kubernetes.version` 会被忽略

## 限制和约束

### ❌ ASK Serverless 不支持 Auto Mode

**重要**：Auto Mode 仅支持 ACK 托管集群，**不支持** ASK Serverless 集群。

| 集群类型 | 支持 Auto Mode? | 原因 |
|---------|----------------|------|
| AckBasic | ❌ | 基础版不支持 |
| AckPro | ❌ | Pro版默认不启用，需使用 AckProAuto |
| **AckProAuto** | ✅ | **唯一支持 Auto Mode 的类型** |
| AskBasic | ❌ | Serverless 集群不支持 |
| AskPro | ❌ | Serverless 集群不支持 |

**API 证据**：尝试在 ASK Pro 上启用 Auto Mode 会导致 API 返回 400 错误：
```json
{
  "code": 400,
  "message": "invalid parameter"
}
```

## 代码实现

### 1. 支持的集群类型 (aliyun.go:214)

```go
supportedTypes := []string{
    "AckBasic",
    "AckPro",
    "AckProAuto",  // 唯一支持 Auto Mode 的类型
    "AskBasic",
    "AskPro",
    // AskProAuto 已移除 - ASK 不支持 Auto Mode
}
```

### 2. 集群类型映射 (aliyun.go:261-286)

```go
switch clusterType {
case "AckBasic":
    clusterProfile = "Default"
    clusterTypeName = "ACK托管集群基础版"
    clusterSpec = "ack.standard"
    enableAutoMode = false
case "AckPro":
    clusterProfile = "Default"
    clusterTypeName = "ACK托管集群Pro版"
    clusterSpec = "ack.pro.small"
    enableAutoMode = false
case "AckProAuto":
    clusterProfile = "Default"
    clusterTypeName = "ACK托管集群Pro版 (智能托管模式)"
    clusterSpec = "ack.pro.small"
    enableAutoMode = true  // ✅ 唯一启用 Auto Mode 的类型
case "AskBasic":
    clusterProfile = "Serverless"
    clusterTypeName = "ACK Serverless集群基础版"
    clusterSpec = "ack.standard"
    enableAutoMode = false
case "AskPro":
    clusterProfile = "Serverless"
    clusterTypeName = "ACK Serverless集群Pro版"
    clusterSpec = "ack.pro.small"
    enableAutoMode = false
default:
    clusterProfile = "Default"
    clusterTypeName = "ACK托管集群Pro版"
    clusterSpec = "ack.pro.small"
    enableAutoMode = false
}
```

### 3. 版本管理提示 (aliyun.go:315-325)

```go
// Log if Auto Mode is enabled and version will be ignored
if enableAutoMode {
    ctx.Log.Warn(fmt.Sprintf(
        "Auto Mode is enabled - kubernetes.version '%s' will be managed by Aliyun and may be overridden",
        version), &pulumi.LogArgs{})
    ctx.Log.Info(fmt.Sprintf(
        "Aliyun will automatically manage the Kubernetes version for optimal performance and security"),
        &pulumi.LogArgs{})
}
```

### 4. ManagedKubernetesClusterArgs (aliyun_managed_k8s.go:30-46)

```go
type ManagedKubernetesClusterArgs struct {
    Name          string
    VpcID         string
    VSwitchIDs    []string
    Version       string
    ServiceCidr   string
    PodCidr       string
    LoginPassword string
    ZoneID        string
    Region        string
    AccessKey     string
    SecretKey     string
    ClusterType   string
    ClusterSpec   string
    Profile       string
    EnableAutoMode bool     // ✨ NEW - Enable Auto Mode (智能托管模式)
}
```

### 5. Auto Mode API 参数 (aliyun_managed_k8s.go:345-352)

```go
// Add Auto Mode (智能托管模式) if enabled
// Auto Mode is only available for Pro Edition clusters
if args.EnableAutoMode {
    body["auto_mode"] = map[string]interface{}{
        "enable": true,
    }
}
```

## 配置文件

### Pulumi.ali.yaml 配置示例

```yaml
# 创建集群
pulumi_ragflow:create_cluster: "true"

# 集群类型选择
pulumi_ragflow:cluster.type: AckProAuto  # 可选: AckBasic, AckPro, AckProAuto, AskBasic, AskPro

# Kubernetes 版本
# 注意：对于 AckProAuto，此设置会被忽略（阿里云自动管理版本）
pulumi_ragflow:kubernetes.version: 1.34.3-aliyun.1

# 其他配置...
pulumi_ragflow:kubernetes.service_cidr: 172.21.0.0/20
pulumi_ragflow:kubernetes.pod_cidr: 10.1.0.0/16
pulumi_ragflow:vswitch.zone: cn-shanghai-b
```

## API 参数映射

### AckProAuto (完整参数)

```json
{
  "cluster_type": "ManagedKubernetes",
  "profile": "Default",
  "cluster_spec": "ack.pro.small",
  "auto_mode": {
    "enable": true
  },
  "name": "ali-ragflow-k8s",
  "version": "1.34.3-aliyun.1",
  "vpcid": "vpc-xxx",
  "vswitch_ids": ["vsw-xxx", "vsw-yyy", "vsw-zzz"],
  "pod_cidr": "10.1.0.0/16",
  "service_cidr": "172.21.0.0/20",
  "login_password": "***"
}
```

## 使用场景

### 何时使用 AckProAuto?

✅ **推荐场景**：
- 生产环境需要高可用性
- 希望减少运维工作负担
- 需要自动故障恢复能力
- 希望阿里云自动管理 Kubernetes 版本
- 需要智能的节点调度和扩缩容

❌ **不推荐场景**：
- 需要完全控制 Kubernetes 版本
- 有专门的运维团队管理集群
- 开发/测试环境（成本较高）
- ASK Serverless 工作负载（不支持 Auto Mode）

### ASK 用户应该使用什么？

| 场景 | 推荐集群类型 | 原因 |
|------|--------------|------|
| 开发/测试 | AskBasic | 经济实惠，配额限制但够用 |
| 生产环境 | AskPro | 高级功能和性能，配额充足 |
| 弹性工作负载 | AskPro | 按需计费，自动弹性伸缩 |

## 验证步骤

### 1. 预览集群创建

```bash
cd pulumi_ragflow

# 配置为 AckProAuto
pulumi config set cluster.type AckProAuto

# 预览部署
pulumi preview
```

预期输出：
```
Creating ACK托管集群Pro版 (智能托管模式) using custom provider
Auto Mode is enabled - kubernetes.version '1.34.3-aliyun.1' will be managed by Aliyun
```

### 2. 执行部署

```bash
pulumi up -y
```

### 3. 验证集群配置

```bash
# 获取集群 ID
CLUSTER_ID=$(pulumi stack output ragflow-k8s-cluster-id)

# 查询集群详情
aliyun cs GET "/clusters/$CLUSTER_ID" | jq '{
  name,
  cluster_spec,
  profile,
  auto_mode,
  state
}'
```

预期结果：
```json
{
  "name": "dev-ragflow-k8s",
  "cluster_spec": "ack.pro.small",
  "profile": "Default",
  "auto_mode": {
    "enable": true
  },
  "state": "running"
}
```

### 4. 验证 NodePool

```bash
# ACK Pro Auto 应该有 NodePool
aliyun cs GET "/clusters/$CLUSTER_ID/nodepools" | jq '.total_count'
```

预期结果：大于 0

## 对比表

| 特性 | AckPro | AckProAuto |
|------|--------|------------|
| Cluster Spec | ack.pro.small | ack.pro.small |
| Multi-AZ | ✅ 3 个 VSwitch | ✅ 3 个 VSwitch |
| Worker Nodes | ✅ 需要 | ✅ 需要 |
| Auto Mode | ❌ | ✅ 启用 |
| 版本管理 | 用户控制 | 阿里云自动管理 |
| 故障恢复 | 手动 | 自动 |
| 运维负担 | 较高 | 低 |

## 注意事项

### ⚠️ kubernetes.version 会被忽略

当使用 `AckProAuto` 时：
- ✅ Pulumi 配置中的 `kubernetes.version` 仍然需要（作为参考）
- ❌ 实际创建的集群版本由阿里云自动决定
- ℹ️ 会在日志中显示警告信息

### ⚠️ 版本升级

- ✅ 阿里云会自动升级 Auto Mode 集群到最新稳定版本
- ❌ 不建议手动干预版本升级
- ℹ️ 可以通过控制台查看当前版本

### ⚠️ 配额限制

- AckProAuto 和 AckPro 共享配额：100 个集群

## 参考文档

- [ACK Auto Mode 官方文档](https://help.aliyun.com/zh/ack/ack-managed-and-ack-dedicated/user-guide/ack-auto-mode-overview)
- [ACK 智能托管介绍](https://www.aliyun.com/product/ack)
- 集群对比分析：[ACK_AUTOMODE_COMPARISON.md](ACK_AUTOMODE_COMPARISON.md)
- 集群类型文档：[ACK_ASK_CLUSTER_TYPES.md](ACK_ASK_CLUSTER_TYPES.md)

## 总结

✅ **完整实现**：已添加对 AckProAuto 的完整支持
✅ **版本管理**：自动模式下 kubernetes.version 会被忽略并警告
✅ **向后兼容**：现有的四个集群类型不受影响
✅ **文档完善**：配置文件和代码注释都已更新
⚠️ **重要限制**：Auto Mode 只支持 ACK 托管集群，不支持 ASK Serverless

系统现在支持全部五种阿里云 Kubernetes 集群类型，Auto Mode 仅限 ACK 托管集群！
