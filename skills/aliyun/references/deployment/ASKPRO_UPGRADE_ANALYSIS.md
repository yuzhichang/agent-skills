# ACK Serverless 集群标准版 vs Pro版 - 配置差异分析

**分析日期**: 2026-02-01
**集群 ID**: ca8c10abb6d5849cbaa71a77645ba4796
**分析方式**: 通过 aliyun CLI 查询升级后的集群配置

## 🔍 核心发现

### 关键差异：cluster_spec

通过 Aliyun CLI 查询升级后的集群配置，发现：

| 字段 | 标准版 (AskBasic) | Pro版 (AskPro) | 差异 |
|------|-----------------|-------------|------|
| **cluster_spec** | `ack.standard` | `ack.pro.small` | ✅ **不同** |
| **cluster_type** | `ManagedKubernetes` | `ManagedKubernetes` | 相同 |
| **profile** | `Serverless` | `Serverless` | 相同 |
| **state** | `running` | `running` | 相同 |

### 升级过程

**在阿里云控制台升级后的变化**：
```
升级前: cluster_spec = "ack.standard"  (标准版)
升级后: cluster_spec = "ack.pro.small"     (Pro版) ✅
```

**其他保持不变**：
- Profile: `Serverless`
- Cluster Type: `ManagedKubernetes`
- Name, Region, Zone 等配置

## 📊 完整配置对比

### 基础配置

| 配置项 | 标准版 | Pro版 | 说明 |
|--------|--------|------|------|
| **集群名称** | ali-ragflow-k8s | ali-ragflow-k8s | 相同 |
| **Cluster Type** | ManagedKubernetes | ManagedKubernetes | 相同 |
| **Profile** | Serverless | Serverless | 相同 |
| **Cluster Spec** | `ack.standard` | `ack.pro.small` | **关键差异** |
| **State** | running | running | 相同 |
| **Size** | 0 | 0 | 相同（无worker nodes） |
| **Version** | 1.34.3-aliyun.1 | 1.34.3-aliyun.1 | 相同 |
| **Region** | cn-shanghai | cn-shanghai | 相同 |
| **Zone** | cn-shanghai-b | cn-shanghai-b | 相同 |

### 网络配置

| 配置项 | 标准版 | Pro版 | 说明 |
|--------|--------|------|------|
| **VPC ID** | vpc-uf62b3iw6wffm8zmvwryz | vpc-uf62b3iw6wffm8zmvwryz | 相同 |
| **VSwitch IDs** | 1个 | 1个 | 相同 |
| **Service CIDR** | 172.21.0.0/20 | 172.21.0.0/20 | 相同 |

## 🎯 关键结论

### 1. **cluster_spec 是区分版本的关键字段**

**API 支持的两个有效值**：
- `ack.standard` - ACK Serverless **标准版**（基础版）
- `ack.pro.small` - ACK Serverless **Pro版**

这修正了之前的理解：
- ❌ 之前认为：两者都使用 `ack.standard`
- ✅ 实际情况：Pro版使用 `ack.pro.small`

### 2. **升级机制**

在阿里云控制台升级时：
- ✅ Cluster spec 自动从 `ack.standard` → `ack.pro.small`
- ✅ Profile 保持 `Serverless` 不变
- ✅ Cluster Type 保持 `ManagedKubernetes` 不变

### 3. **配额限制**

| 版本 | 配额限制 | 说明 |
|------|---------|------|
| **标准版 (AskBasic)** | 2 个集群 | 开发/测试环境 |
| **Pro版 (AskPro)** | 100 个集群 | 生产环境 |

### 4. **功能差异（推测）**

Pro版相比标准版可能包含：

- **性能**：
  - 更高的资源调度优先级
  - 更快的弹性伸缩响应
  - 更高的可用性 SLA

- **功能**：
  - 更多的高级特性支持
  - 更强大的监控和诊断工具
  - 更优先的技术支持

- **稳定性**：
  - 更长的服务保障时间
  - 更快的故障恢复时间

## 📝 代码更新建议

基于这个发现，需要更新代码中的 cluster_spec 映射：

### 当前错误的映射

```go
case "AskBasic":
    clusterSpec = "ack.standard"  // ✅ 正确
case "AskPro":
    clusterSpec = "ack.standard"  // ❌ 错误！应该是 ack.pro.small
```

### 正确的映射

```go
case "AskBasic":
    clusterProfile = "Serverless"
    clusterTypeName = "ACK Serverless集群基础版"
    clusterSpec = "ack.standard"  // 标准版
case "AskPro":
    clusterProfile = "Serverless"
    clusterTypeName = "ACK Serverless集群Pro版"
    clusterSpec = "ack.pro.small"  // Pro版 ✅
```

## 🔄 下一步行动

1. **更新 aliyun.go 中的 cluster_spec 映射**
2. **删除旧集群，重新部署 AskPro** 验证正确的 cluster_spec
3. **更新所有文档**以反映正确的 cluster_spec 值

## 🎯 验证步骤

1. 删除当前集群
2. 修改代码使用 `ack.pro.small`
3. 重新部署 AskPro
4. 验证新创建的集群在控制台显示为"Pro版"

---

**分析结论**：

✅ **发现了真正的区分机制**：cluster_spec 是区分标准版和 Pro版的关键字段
- 标准版: `ack.standard`
- Pro版: `ack.pro.small`

⚠️ **当前代码错误**：AskPro 使用了错误的 cluster_spec (`ack.standard`)

📝 **需要修正**：更新代码以使用正确的 cluster_spec 值
