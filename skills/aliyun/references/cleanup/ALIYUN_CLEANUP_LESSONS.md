# Aliyun 资源清理 - 经验总结

## ✅ 成功的清理顺序

经过实际验证，正确的资源删除顺序是：

```
1. VSwitch (交换机)
   ↓
2. SecurityGroup (安全组)
   ↓
3. VPC (虚拟私有云) ← 最后删除
```

### 为什么这个顺序很重要？

**依赖关系**:
- VPC 是最上层的资源
- VSwitch 和 SecurityGroup 依赖于 VPC
- ENI 关联到 VSwitch 和 SecurityGroup

**删除规则**:
- ✅ 自下而上删除 (先删除依赖项，再删除被依赖的资源)
- ❌ 自上而下删除会导致依赖错误

## 🔧 实际清理过程

### 步骤 1: 通过控制台删除 VSwitch

**为什么用控制台？**
- 控制台有**级联删除**功能
- 能自动处理孤儿 ENI
- 比 CLI 权限更强

**操作**:
1. 访问 https://ecs.console.aliyun.com
2. 进入 "网络和安全" → "虚拟交换机"
3. 选择 VSwitch 并删除
4. 系统会自动清理关联的孤儿 ENI

### 步骤 2: 删除安全组

```bash
aliyun ecs DeleteSecurityGroup \
  --RegionId cn-shanghai \
  --SecurityGroupId sg-uf64gawf5mu02hwkgjvj
```

### 步骤 3: Pulumi destroy 清理剩余资源

```bash
cd pulumi_ragflow
pulumi destroy -y -s ali
```

Pulumi 会自动删除 VPC 和其他剩余资源。

## ❌ 之前的错误做法

之前尝试直接删除 VPC：
```bash
# ❌ 错误 - 会失败
aliyun vpc DeleteVpc --RegionId cn-shanghai --VpcId vpc-xxx
# 错误: DependencyViolation.VSwitch
```

## 📝 最佳实践

### 清理前检查

```bash
# 1. 检查 VPC 资源
aliyun vpc DescribeVpcs --RegionId cn-shanghai

# 2. 检查 VSwitch
aliyun vpc DescribeVSwitches --RegionId cn-shanghai

# 3. 检查安全组
aliyun ecs DescribeSecurityGroups --RegionId cn-shanghai

# 4. 检查 ENI
aliyun ecs DescribeNetworkInterfaces --RegionId cn-shanghai
```

### 自动清理脚本

使用 [cleanup_aliyun_v3.sh](cleanup_aliyun_v3.sh) 按正确顺序清理：

```bash
bash cleanup_aliyun_v3.sh
```

### 推荐的工作流

**方案 1: 纯 CLI (适合无孤儿 ENI)**
```bash
# 1. 按顺序删除
bash cleanup_aliyun_v3.sh

# 2. Pulumi 清理
pulumi destroy -y -s <stack-name>
```

**方案 2: 混合模式 (适合孤儿 ENI)** ⭐
```bash
# 1. 通过控制台删除 VSwitch (处理孤儿 ENI)
#    https://ecs.console.aliyun.com → 网络和安全 → 虚拟交换机

# 2. CLI 删除安全组
aliyun ecs DeleteSecurityGroup --RegionId cn-shanghai --SecurityGroupId <sg-id>

# 3. Pulumi destroy
pulumi destroy -y -s <stack-name>
```

**方案 3: 纯 Pulumi (最佳，如果部署正常)**
```bash
# Pulumi 会按正确顺序自动删除
pulumi destroy -y -s <stack-name>
```

## 🔍 孤儿 ENI 问题

### 问题原因

当 ECI 容器异常终止时，关联的 ENI 可能不会被自动清理。

### 解决方案对比

| 方法 | 优点 | 缺点 |
|------|------|------|
| **控制台删除** ⭐ | 自动处理依赖，支持级联删除 | 需要手动操作 |
| **CLI 删除** | 可自动化 | 无法处理孤儿 ENI |
| **提交工单** | 彻底解决 | 响应慢 (24-48h) |
| **等待自动清理** | 无需操作 | 可能等待很久 |

### 推荐方案

**如果遇到孤儿 ENI:**
1. 先通过控制台删除 VSwitch (会自动清理 ENI)
2. 然后用 CLI 删除安全组
3. 最后用 Pulumi destroy 清理剩余资源

## 📊 资源依赖关系图

```
VPC (vpc-xxx)
├── VSwitch (vsw-xxx)
│   ├── ENI (eni-xxx) ← 可能成为孤儿
│   └── ECI/ECS 实例
├── SecurityGroup (sg-xxx)
│   └── ENI (eni-xxx) ← 关联到安全组
├── RouteTable (vtb-xxx)
└── NATGateway (ngw-xxx)
```

删除顺序: **ENI → VSwitch/SG → RouteTable/NAT → VPC**

## ✅ 验证清理结果

```bash
# 检查 VPC
aliyun vpc DescribeVpcs --RegionId cn-shanghai

# 检查 ACR (应该保留)
aliyun cr ListInstance

# 检查 OSS (应该保留)
aliyun oss ls

# 检查 RAM (应该保留)
aliyun ram ListUsers
```

## 总结

1. **删除顺序至关重要**: VSwitch → SecurityGroup → VPC
2. **控制台比 CLI 更强大**: 能处理孤儿 ENI 等边缘情况
3. **Pulumi destroy 最简单**: 如果资源正常，直接用 Pulumi 清理
4. **混合模式最可靠**: 控制台处理问题资源 + CLI/Pulumi 处理常规资源

## 相关文档

- [ALIYUN_CLEANUP_REPORT.md](ALIYUN_CLEANUP_REPORT.md) - 清理报告
- [ORPHAN_ENI_CLEANUP.md](ORPHAN_ENI_CLEANUP.md) - 孤儿 ENI 处理指南
- [cleanup_aliyun_v3.sh](cleanup_aliyun_v3.sh) - 正确顺序的清理脚本
