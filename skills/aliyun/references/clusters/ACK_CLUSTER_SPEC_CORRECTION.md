# ACK/ASK Cluster Spec - Final Correction

**Date**: 2026-02-01
**Status**: ✅ **CORRECTED** - Based on actual cluster comparison from Aliyun console

## Executive Summary

通过对比两个真实的 ACK 集群，发现了 cluster_spec 的**正确映射关系**。

## Cluster Comparison

### Clusters Analyzed

| Cluster Name | Edition | cluster_spec | profile | Source |
|--------------|---------|--------------|---------|--------|
| **test** | ACK 托管集群**基础版** | `ack.standard` | `Default` | Aliyun console |
| **automode-cluster-NnnOuI** | ACK 托管集群**Pro版** | `ack.pro.small` | `Default` | Aliyun console |

### Key Discovery

**✅ Confirmed**: cluster_spec 参数明确区分**基础版**和**Pro版**：

- `ack.standard` → **基础版** (Basic Edition)
- `ack.pro.small` → **Pro版** (Pro Edition)

## Correct cluster_spec Mapping

基于实际集群对比，四个集群类型的正确映射为：

| Cluster Type | Edition | profile | cluster_spec |
|--------------|---------|---------|--------------|
| **AckBasic** | 基础版 | `Default` | `ack.standard` |
| **AckPro** | Pro版 | `Default` | `ack.pro.small` |
| **AskBasic** | 基础版 | `Serverless` | `ack.standard` |
| **AskPro** | Pro版 | `Serverless` | `ack.pro.small` |

## Logical Consistency

这个映射完全符合逻辑：

1. **"ack.standard"** = 标准版/基础版
   - 用于 AckBasic 和 AskBasic
   - 经济实惠，适合开发/测试

2. **"ack.pro.small"** = Pro 版
   - 用于 AckPro 和 AskPro
   - 高级功能，适合生产环境

3. **统一的版本区分机制**
   - 基础版 ↔ Pro版 的区别通过 cluster_spec 参数统一体现
   - 无论是 ACK (profile=Default) 还是 ASK (profile=Serverless)

## Verification Commands

### Verify ACK Basic Cluster

```bash
# Query test cluster (ACK Basic)
aliyun cs GET /clusters/test | jq '{name, cluster_spec, profile}'
```

Expected output:
```json
{
  "name": "test",
  "cluster_spec": "ack.standard",
  "profile": "Default"
}
```

### Verify ACK Pro Cluster

```bash
# Query automode-cluster-NnnOuI (ACK Pro)
aliyun cs GET /clusters/automode-cluster-NnnOuI | jq '{name, cluster_spec, profile}'
```

Expected output:
```json
{
  "name": "automode-cluster-NnnOuI",
  "cluster_spec": "ack.pro.small",
  "profile": "Default"
}
```

## Implementation Changes

### Fixed in aliyun.go:252-267

**Before** (INCORRECT):
```go
case "AckBasic":
    clusterProfile = "Default"
    clusterTypeName = "ACK托管集群基础版"
    clusterSpec = "ack.pro.small" // ❌ WRONG
```

**After** (CORRECT):
```go
case "AckBasic":
    clusterProfile = "Default"
    clusterTypeName = "ACK托管集群基础版"
    clusterSpec = "ack.standard" // ✅ CORRECT - Basic Edition
```

### Complete Correct Mapping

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
}
```

## Summary

### ❌ Previous Misunderstanding

我之前错误地认为：
- AckBasic 和 AckPro 使用相同的 cluster_spec (`ack.pro.small`)
- 只有 ASK 的 Basic 和 Pro 通过 cluster_spec 区分

### ✅ Correct Understanding

实际上：
- **所有四个集群类型**都通过 cluster_spec 区分版本
- `ack.standard` 用于基础版（AckBasic + AskBasic）
- `ack.pro.small` 用于 Pro版（AckPro + AskPro）

### Why This Makes Sense

1. **命名清晰**：
   - "standard" = 标准版/基础版
   - "pro.small" = Pro 版

2. **统一机制**：
   - 基础版 ↔ Pro版 的升级/降级通过修改 cluster_spec 实现
   - 控制台升级集群时实际上就是修改这个参数

3. **API 简洁**：
   - 只需要两个 cluster_spec 值覆盖四个集群类型
   - 通过 profile 参数区分 ACK vs ASK
   - 通过 cluster_spec 参数区分基础版 vs Pro版

## Lessons Learned

1. **Always verify with real clusters** - 理论分析不如实际集群验证
2. **User feedback is critical** - 用户的质疑推动了正确的发现
3. **Documentation can be misleading** - 官方文档可能不完整或过时
4. **Console behavior is authoritative** - 控制台的实际操作揭示了 API 的真实行为

## References

- Cluster 1 (test): `/tmp/cluster-test-basic.json`
- Cluster 2 (automode-cluster-NnnOuI): `/tmp/all-clusters-full.json`
- Fixed code: [aliyun.go:252-267](aliyun.go#L252-L267)
- Updated docs: [ACK_ASK_CLUSTER_TYPES.md](ACK_ASK_CLUSTER_TYPES.md)
