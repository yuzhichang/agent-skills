# ACK 智能托管模式 (Auto Mode) 对比分析

**Date**: 2026-02-01
**Analysis**: 对比三个 ACK 集群的配置差异

## 集群对比

### 1. test - ACK 托管集群基础版

```json
{
  "name": "test",
  "cluster_spec": "ack.standard",
  "profile": "Default",
  "auto_mode": null,
  "cluster_id": "c3f8ad11236324fde9dbb6baed5144a8e"
}
```

**特征**：
- ✅ 基础版（使用 `ack.standard`）
- ❌ 未开启智能托管模式
- ✅ ACK 托管集群（profile="Default"）

### 2. test2 - ACK 托管集群 Pro版

```json
{
  "name": "test2",
  "cluster_spec": "ack.pro.small",
  "profile": "Default",
  "auto_mode": null,
  "cluster_id": "c82f05cdb974e4da08125501f080dc0ae"
}
```

**特征**：
- ✅ Pro版（使用 `ack.pro.small`）
- ❌ 未开启智能托管模式
- ✅ ACK 托管集群（profile="Default"）

### 3. automode-cluster-NnnOuI - ACK 托管集群 Pro版 + 智能托管

```json
{
  "name": "automode-cluster-NnnOuI",
  "cluster_spec": "ack.pro.small",
  "profile": "Default",
  "auto_mode": {
    "enable": true
  },
  "cluster_id": "c64cfed374c3e4721bd4d0159ac96bb85"
}
```

**特征**：
- ✅ Pro版（使用 `ack.pro.small`）
- ✅ **开启智能托管模式** (`auto_mode.enable: true`)
- ✅ ACK 托管集群（profile="Default"）

## 关键发现

### cluster_spec 与版本的关系

| 集群 | 版本 | cluster_spec | auto_mode |
|------|------|--------------|-----------|
| test | 基础版 | `ack.standard` | `null` (未开启) |
| test2 | Pro版 | `ack.pro.small` | `null` (未开启) |
| automode-cluster-NnnOuI | Pro版 | `ack.pro.small` | `{"enable": true}` (开启) |

### 智能托管模式 (Auto Mode)

**定义**：Auto Mode 是阿里云 ACK 托管集群的**智能托管模式**，提供更智能的运维能力。

**技术实现**：
- **参数**：`auto_mode.enable: true`
- **适用范围**：仅限 ACK Pro 版集群（`cluster_spec: ack.pro.small`）
- **独立性**：与 cluster_spec 无关，是独立的配置项

### 版本与功能矩阵

| 配置项 | test (基础版) | test2 (Pro版) | automode (Pro版+智能托管) |
|--------|--------------|---------------|---------------------------|
| **cluster_spec** | `ack.standard` | `ack.pro.small` | `ack.pro.small` |
| **profile** | `Default` | `Default` | `Default` |
| **auto_mode.enable** | - | - | `true` |
| **版本类型** | 基础版 | Pro版 | Pro版 |
| **智能托管** | ❌ | ❌ | ✅ |

## 关键结论

### 1. cluster_spec 完全区分版本

✅ **确认**：
- `ack.standard` = 基础版（test 集群）
- `ack.pro.small` = Pro版（test2 和 automode-cluster-NnnOuI 集群）

### 2. Auto Mode 是独立的增强功能

✅ **确认**：
- Auto Mode 通过 `auto_mode.enable: true` 单独控制
- 仅在 Pro 版集群上可用
- **不改变** cluster_spec 值
- test2 和 automode-cluster-NnnOuI 都使用 `ack.pro.small`，区别仅在 auto_mode 参数

### 3. 配置优先级

创建 ACK Pro 版集群时有两个独立选择：

**选择 1：版本类型**（通过 cluster_spec）
- 基础版：`cluster_spec: "ack.standard"`
- Pro版：`cluster_spec: "ack.pro.small"`

**选择 2：智能托管模式**（通过 auto_mode）
- 不开启：`auto_mode: null` 或不设置
- 开启：`auto_mode: {enable: true}`（仅 Pro 版可用）

## API 参数映射

### ACK 基础版 (test)

```json
{
  "cluster_type": "ManagedKubernetes",
  "profile": "Default",
  "cluster_spec": "ack.standard",
  "auto_mode": null
}
```

### ACK Pro版 (test2)

```json
{
  "cluster_type": "ManagedKubernetes",
  "profile": "Default",
  "cluster_spec": "ack.pro.small",
  "auto_mode": null
}
```

### ACK Pro版 + 智能托管 (automode-cluster-NnnOuI)

```json
{
  "cluster_type": "ManagedKubernetes",
  "profile": "Default",
  "cluster_spec": "ack.pro.small",
  "auto_mode": {
    "enable": true
  }
}
```

## 对 Pulumi 实现的启示

### 当前实现状态

✅ **已正确实现**：
- AckBasic 使用 `cluster_spec: "ack.standard"` ✅
- AckPro 使用 `cluster_spec: "ack.pro.small"` ✅

❌ **未实现**：
- **智能托管模式** (auto_mode) - 当前代码中未支持

### 建议的改进

可以在 aliyun.go 中添加对 Auto Mode 的支持：

```go
// 新增配置项
autoMode := p.cfg.Get("auto_mode") // "enabled" or "disabled"

if clusterType == "AckPro" && autoMode == "enabled" {
    // 为 ACK Pro 版启用智能托管模式
    args["auto_mode"] = map[string]interface{}{
        "enable": true,
    }
}
```

### 配置示例 (Pulumi.ali.yaml)

```yaml
# ACK Pro 版集群类型
pulumi_ragflow:cluster.type: AckPro

# 智能托管模式（可选，仅 AckPro 支持）
pulumi_ragflow:auto_mode: "enabled"  # 或 "disabled"
```

## 智能托管模式 (Auto Mode) 的优势

根据阿里云官方文档，Auto Mode 提供以下功能：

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

## 总结

### 核心发现

1. ✅ **cluster_spec 完全决定版本类型**：
   - `ack.standard` = 基础版
   - `ack.pro.small` = Pro版

2. ✅ **auto_mode 是独立的增强功能**：
   - 不影响 cluster_spec
   - 仅在 Pro 版可用
   - 通过 `auto_mode.enable: true` 启用

3. ✅ **Pro 版有两种配置**：
   - 标准Pro版：`cluster_spec: ack.pro.small` + `auto_mode: null`
   - 智能托管Pro版：`cluster_spec: ack.pro.small` + `auto_mode: {enable: true}`

### 实现完整性

当前 Pulumi 实现：
- ✅ 正确支持 AckBasic (cluster_spec: ack.standard)
- ✅ 正确支持 AckPro (cluster_spec: ack.pro.small)
- ❌ **不支持 Auto Mode 配置**（未来增强）

### 参考文档

- Aliyun ACK Auto Mode: [官方文档](https://help.aliyun.com/zh/ack/ack-managed-and-ack-dedicated/user-guide/ack-auto-mode-overview)
- 集群对比数据: `/tmp/cluster-comparison.json`
