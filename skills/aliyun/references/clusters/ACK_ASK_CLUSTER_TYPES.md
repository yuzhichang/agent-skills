# ACK/ASK 集群类型支持文档

**更新日期**: 2026-02-01

## 概述

Pulumi RAGFlow 项目现已支持阿里云 Kubernetes 的全部四种集群类型：

1. **AckBasic** - ACK 托管集群 基础版
2. **AckPro** - ACK 托管集群 Pro版
3. **AskBasic** - ACK Serverless 集群 基础版
4. **AskPro** - ACK Serverless 集群 Pro版

## 集群类型对比

**配额信息来源**: [阿里云配额控制台](https://quotas.console.aliyun.com/products/csk/quotas)

| 特性 | AckBasic | AckPro | AskBasic | AskPro |
|------|----------|--------|----------|--------|
| **中文名称** | ACK托管集群基础版 | ACK托管集群Pro版 | ACK Serverless集群基础版 | ACK Serverless集群Pro版 |
| **Cluster Type** | ManagedKubernetes | ManagedKubernetes | ManagedKubernetes | ManagedKubernetes |
| **Profile** | Default | Default | Serverless | Serverless |
| **Cluster Spec** | ack.standard | ack.pro.small | ack.standard | ack.pro.small |
| **Worker Nodes** | 需要 (NodePool) | 需要 (NodePool) | 不需要 | 不需要 |
| **VSwitch 数量** | 1 个 (单 AZ) | 3 个 (多 AZ 高可用) | 2 个 (控制平面 + pods) | 2 个 (控制平面 + pods) |
| **Pod CIDR** | 必需 | 必需 | 不需要 | 不需要 |
| **Login Password** | 必需 | 必需 | 不需要 | 不需要 |
| **配额** | TBD¹ | 100 | 2 | 100 |
| **适用场景** | 开发/测试，经济实惠 | 生产环境，高可用性 | 开发/测试，弹性工作负载 | 生产环境，无服务器工作负载 |

**注**：
1. TBD (To Be Determined) - 请在配额控制台查看 AckBasic 的具体配额限制
2. **cluster_spec 区分版本**：`ack.standard` 用于基础版（AckBasic 和 AskBasic），`ack.pro.small` 用于 Pro 版（AckPro 和 AskPro）

## 配置方法

在 `Pulumi.ali.yaml` 中设置集群类型：

```yaml
# 创建集群
pulumi_ragflow:create_cluster: "true"

# 选择集群类型
pulumi_ragflow:cluster.type: AskBasic  # 可选: AckBasic, AckPro, AskBasic, AskPro
```

### 集群类型配置示例

#### 1. AckBasic (ACK 托管集群 基础版)

```yaml
pulumi_ragflow:cluster.type: AckBasic
pulumi_ragflow:kubernetes.pod_cidr: 10.1.0.0/16  # 必需
pulumi_ragflow:kubernetes.login_password: "YourPassword123"  # 必需
```

**特点**：
- 单可用区部署
- 需要创建 worker nodes (NodePool)
- 经济实惠，适合开发/测试环境

#### 2. AckPro (ACK 托管集群 Pro版)

```yaml
pulumi_ragflow:cluster.type: AckPro
pulumi_ragflow:kubernetes.pod_cidr: 10.1.0.0/16  # 必需
pulumi_ragflow:kubernetes.login_password: "YourPassword123"  # 必需
pulumi_ragflow:vswitch.zone: cn-shanghai-b  # 将自动创建 3 个 AZ 的 VSwitch
```

**特点**：
- 多可用区部署（3 个 AZ），高可用性
- 需要创建 worker nodes (NodePool)
- 适合生产环境

#### 3. AskBasic (ACK Serverless 集群 基础版)

```yaml
pulumi_ragflow:cluster.type: AskBasic
# 不需要 PodCidr 和 LoginPassword
# 不需要创建 worker nodes
```

**特点**：
- 单可用区部署
- 无需 worker nodes，自动弹性伸缩
- 按实际使用计费
- 适合开发/测试、弹性工作负载

#### 4. AskPro (ACK Serverless 集群 Pro版)

```yaml
pulumi_ragflow:cluster.type: AskPro
# 不需要 PodCidr 和 LoginPassword
# 不需要创建 worker nodes
```

**特点**：
- 单可用区部署
- 无需 worker nodes，自动弹性伸缩
- 提供 Pro 版的高级功能和性能
- 适合生产环境的无服务器工作负载

## 代码实现

### 1. 集群类型映射 (aliyun.go:228-258)

```go
switch clusterType {
case "AckBasic":
    clusterProfile = "Default"
    clusterTypeName = "ACK托管集群基础版"
    clusterSpec = "ack.standard" // Basic Edition
case "AckPro":
    clusterProfile = "Default"
    clusterTypeName = "ACK托管集群Pro版"
    clusterSpec = "ack.pro.small" // Pro Edition
case "AskBasic":
    clusterProfile = "Serverless"
    clusterTypeName = "ACK Serverless集群基础版"
    clusterSpec = "ack.standard" // Basic Edition
case "AskPro":
    clusterProfile = "Serverless"
    clusterTypeName = "ACK Serverless集群Pro版"
    clusterSpec = "ack.pro.small" // Pro Edition
default:
    // Default to AckPro for backward compatibility
    clusterProfile = "Default"
    clusterTypeName = "ACK托管集群Pro版"
    clusterSpec = "ack.pro.small"
}
```

### 2. VSwitch 创建逻辑 (aliyun.go:301-360)

- **AckBasic**: 创建 1 个 VSwitch（单 AZ）
- **AckPro**: 创建 3 个 VSwitch（多 AZ 高可用）
- **AskBasic**: 创建 2 个 VSwitch（控制平面 + pods）
- **AskPro**: 创建 2 个 VSwitch（控制平面 + pods）

### 3. NodePool 创建逻辑 (aliyun.go:431-514)

- **AckBasic** 和 **AckPro**: 创建 worker node pool
- **AskBasic** 和 **AskPro**: 跳过 node pool 创建（serverless）

## API 参数映射

### AckBasic

```json
{
  "cluster_type": "ManagedKubernetes",
  "profile": "Default",
  "cluster_spec": "ack.standard",
  "pod_cidr": "10.1.0.0/16",  // 必需
  "login_password": "***"       // 必需
}
```

### AckPro

```json
{
  "cluster_type": "ManagedKubernetes",
  "profile": "Default",
  "cluster_spec": "ack.pro.small",
  "pod_cidr": "10.1.0.0/16",  // 必需
  "login_password": "***"       // 必需
}
```

### AskBasic

```json
{
  "cluster_type": "ManagedKubernetes",
  "profile": "Serverless",
  "cluster_spec": "ack.standard",
  "vswitch_ids": ["vsw-xxx"],         // 控制平面
  "pod_vswitch_ids": ["vsw-yyy"]      // pods
  // 不需要 pod_cidr 和 login_password
}
```

### AskPro

```json
{
  "cluster_type": "ManagedKubernetes",
  "profile": "Serverless",
  "cluster_spec": "ack.pro.small",
  "vswitch_ids": ["vsw-xxx"],         // 控制平面
  "pod_vswitch_ids": ["vsw-yyy"]      // pods
  // 不需要 pod_cidr 和 login_password
}
```

## 参考文档

- [ACK 集群概览](https://help.aliyun.com/zh/ack/ack-managed-and-ack-dedicated/user-guide/ack-cluster-overview)
- [ASK Pro 集群概览](https://help.aliyun.com/zh/ack/serverless-kubernetes/user-guide/ask-pro-cluster-overview)
- [Aliyun Go SDK](https://github.com/aliyun/alibaba-cloud-sdk-go)

## 迁移指南

### 从旧配置迁移

如果您之前使用的是 `"Acs"` 或 `"Ask"` 配置：

```yaml
# 旧配置（已废弃）
pulumi_ragflow:cluster.type: Acs
pulumi_ragflow:cluster.type: Ask

# 新配置（推荐）
pulumi_ragflow:cluster.type: AskBasic
```

### 从 ACK Pro 迁移到 ASK

1. 修改配置：
   ```yaml
   pulumi_ragflow:cluster.type: AskBasic  # 或 AskPro
   ```

2. 删除 `pod_cidr` 和 `login_password` 配置（不再需要）

3. 删除现有的 worker node pool 资源（如果存在）

4. 运行 `pulumi up` 创建新的 ASK 集群

## 验证步骤

### 1. 预览集群类型

```bash
cd pulumi_ragflow
pulumi preview | grep "Creating.*集群"
```

应该显示对应的集群类型名称（如 "ACK托管集群Pro版"、"ACK Serverless集群基础版" 等）。

### 2. 验证集群配置

```bash
# 获取集群 ID
CLUSTER_ID=$(pulumi stack output ragflow-k8s-cluster-id)

# 查询集群详情
aliyun cs GET "/clusters/$CLuster_ID" | jq '{name, profile, cluster_spec, state}'
```

### 3. 验证 NodePool（仅 ACK）

```bash
# ACK 集群应该有 NodePool
aliyun cs GET "/clusters/$CLUSTER_ID/nodepools" | jq '.total_count'

# ASK 集群应该返回 null 或 0
```

## 常见问题

### Q1: 我应该选择哪种集群类型？

**开发/测试环境**：
- 经济型选择：AckBasic
- 无服务器体验：AskBasic

**生产环境**：
- 需要高可用性：AckPro
- 无服务器工作负载：AskPro

### Q2: AckBasic 和 AckPro 的主要区别是什么？

- **VSwitch 数量**：AckBasic 使用 1 个（单 AZ），AckPro 使用 3 个（多 AZ）
- **可用性**：AckPro 提供更高的可用性保证
- **配额**：AckPro 为 100，AckBasic 请查看配额控制台

### Q3: AskBasic 和 AskPro 的主要区别是什么？

- **cluster_spec**：AskBasic 使用 `ack.standard`，AskPro 使用 `ack.pro.small`
- **功能**：AskPro 提供更多高级功能和性能优化
- **配额**：AskBasic 为 2，AskPro 为 100

### Q4: 如何在不删除集群的情况下切换集群类型？

不支持直接切换。您需要：
1. 删除现有集群
2. 修改 `cluster.type` 配置
3. 创建新集群

或者，您可以创建新集群并迁移工作负载。

### Q5: ASK 集群为什么需要 2 个 VSwitch？

ASK 使用 2 个不同的 VSwitch：
- **vswitch_ids[0]**：用于集群控制平面（API server endpoint）
- **pod_vswitch_ids[1]**：用于运行 pods

这种分离提供了更好的网络隔离和管理。

## 总结

✅ **完整支持**：全部四种 Aliyun Kubernetes 集群类型
✅ **向后兼容**：旧的 "Ask" 配置自动转换为 "AskBasic"
✅ **灵活配置**：根据使用场景选择合适的集群类型
✅ **文档完善**：详细的配置说明和迁移指南

系统已准备好根据您的需求部署任何一种 Aliyun Kubernetes 集群类型。
