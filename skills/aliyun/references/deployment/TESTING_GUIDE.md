# Aliyun K8s Fixes - Verification Guide

本文档说明如何验证两个关键问题已经修复：

## 问题修复摘要

### 问题1：Nodepool 每次都被重新创建
**原因**：`NewManagedNodePool` 检查 `if resource.NodePoolID != ""` 永远是 false

**修复方案**：
- 添加 `findNodePoolByName()` 方法，通过 Aliyun API 查询已存在的 nodepool
- 在创建前调用 API 检查，如果发现同名 nodepool 则复用
- [aliyun_managed_k8s.go:817-882](aliyun_managed_k8s.go#L817-L882) - API 查询实现
- [aliyun_managed_k8s.go:532-550](aliyun_managed_k8s.go#L532-L550) - 创建前检查逻辑

### 问题2：Kubeconfig 存储在 Pulumi state 中
**原因**：`ctx.Export("ragflow-k8s-kubeconfig", ...)` 将 kubeconfig 存储到 state

**修复方案**：
- 删除 kubeconfig 的 export，避免存储到 state
- 改为动态获取，只在需要时调用 `GetClusterKubeconfig()`
- [aliyun.go:441](aliyun.go#L441) - 只导出 cluster-id
- [aliyun.go:445-460](aliyun.go#L445-L460) - 动态获取 kubeconfig

## 自动验证

运行验证脚本：

```bash
cd pulumi_ragflow
bash verify_fixes.sh ali
```

这会检查：
- ✓ kubeconfig 不在 Pulumi state 中
- ✓ nodepool 在创建前检查 API
- ✓ 所有必要的函数和方法存在

## 手动验证步骤

### 准备工作：安装 Aliyun CLI

```bash
# 安装 aliyun CLI
wget https://aliyuncli.alicdn.com/aliyun-cli-linux-latest-amd64.tgz
tar -xzf aliyun-cli-linux-latest-amd64.tgz
sudo mv aliyun /usr/local/bin/

# 配置认证
aliyun configure
```

### 1. 清理 Pulumi State 中的 Nodepool（重要）

```bash
cd pulumi_ragflow

# 查看当前 Pulumi state 中的资源
pulumi stack --stack ali

# 如果 state 中有 nodepool 资源（ali-ragflow-k8s-nodepool），需要先删除
# 这样可以验证代码是否正确检测已存在的 nodepool
pulumi state delete --stack ali 'ali-ragflow-k8s-nodepool'

# 确认 nodepool 已从 state 中删除
pulumi stack --stack ali
```

### 2. 记录 Aliyun 中的实际 Nodepool 状态

```bash
# 记录当前 Aliyun 中实际存在的 nodepool
CLUSTER_ID=$(pulumi stack output ragflow-k8s-cluster-id)
echo "=== Actual nodepools in Aliyun BEFORE pulumi up ==="
aliyun cs GET "/clusters/$CLUSTER_ID/nodepools" 2>&1 | jq '{count: .TotalCount, nodepools: [.nodepools[] | {id: .nodepool_info.nodepool_id, name: .nodepool_info.name, state: .status.state}]}'
```

### 3. 运行 Pulumi 部署

```bash
pulumi up --stack ali --yes
```

### 4. 第二次运行验证（关键步骤）

```bash
# 再次运行 pulumi up
pulumi up --stack ali --yes

# 部署完成后，检查 Aliyun 中的 nodepool
echo "=== Actual nodepools in Aliyun AFTER pulumi up ==="
aliyun cs GET "/clusters/$CLUSTER_ID/nodepools" 2>&1 | jq '{count: .TotalCount, nodepools: [.nodepools[] | {id: .nodepool_info.nodepool_id, name: .nodepool_info.name, state: .status.state}]}'
```

**对比结果判断**：
- ✅ 如果问题已修复：两次的 nodepool **数量** 相同，**ID 列表** 也相同
- ❌ 如果问题未修复：第二次运行后会创建新的 nodepool，数量会增加，会出现新的 nodepool ID

### 3. 验证 State 文件（kubeconfig 检查）

```bash
# 检查 state 文件的输出
pulumi stack output --json | jq 'keys'
```

**预期输出**：
```json
[
  "cluster_endpoint",
  "es_endpoint",
  "mysql_endpoint",
  "ragflow-k8s-cluster-id",
  "vpc_id",
  "vswitch_ids"
]
```

**不应该有**：
- ❌ `"ragflow-k8s-kubeconfig"`
- ❌ `"kubeconfig"`

### 4. 验证 Stack Outputs

```bash
pulumi stack output --json | jq .
```

**预期输出**：
```json
{
  "ragflow-k8s-cluster-id": "cf4f8dc14070441eeba597fac25f9fcdd"  // ✓ 存在
  // ❌ 不应该有 kubeconfig
}
```

### 5. 验证动态 Kubeconfig 获取

```bash
# 获取 cluster id
CLUSTER_ID=$(pulumi stack output ragflow-k8s-cluster-id)

# 使用 GetClusterKubeconfig 函数动态获取
# (需要从代码或日志中验证这个函数被调用)
```

## 关键代码位置

### Nodepool 检查逻辑
**文件**: [aliyun_managed_k8s.go](aliyun_managed_k8s.go)

```go
// Line 532-550: API 检查
ctx.Log.Info(fmt.Sprintf("Checking if node pool '%s' already exists...", args.Name))
existingNodePoolID, err := resource.findNodePoolByName(ctx, csClient, args.ClusterID, args.Name)
if err == nil && existingNodePoolID != "" {
    ctx.Log.Info(fmt.Sprintf("✓ Node pool already exists: %s", args.Name))
    resource.NodePoolID = existingNodePoolID
    return resource, nil  // 直接返回，不创建
}

// Line 553: 只有在没找到时才创建
nodePoolID, err := resource.create(ctx, args)
```

### Kubeconfig 动态获取
**文件**: [aliyun.go](aliyun.go)

```go
// Line 441: 只导出 cluster ID
ctx.Export("ragflow-k8s-cluster-id", clusterID)

// Line 445-460: 动态获取 kubeconfig（不存储到 state）
kubeconfigOutput := clusterID.ApplyT(func(clusterIDStr interface{}) string {
    kubeconfig, err := GetClusterKubeconfig(clusterID, region, accessKey, secretKey, false)
    // ... 返回 kubeconfig，但不 export
})
```

## 故障排查

### 如果 nodepool 还是被重复创建

1. 检查 API 调用是否成功：
   ```bash
   # 查看日志中的 "Checking if node pool..."
   pulumi up --stack ali 2>&1 | grep "Checking if node pool"
   ```

2. 检查 Aliyun API 返回：
   ```bash
   # 查看日志中的 "DescribeNodePools API response"
   pulumi up --stack ali 2>&1 | grep "DescribeNodePools"
   ```

3. 手动调用 API 验证 nodepool 存在：
   ```bash
   aliyun cs DescribeNodePools --ClusterId <cluster-id>
   ```

### 如果 kubeconfig 还是在 state 中

1. 检查是否有 export 语句：
   ```bash
   grep -n 'Export.*kubeconfig' aliyun.go
   ```
   应该找不到任何结果

2. 检查 state 文件：
   ```bash
   jq '.outputs | keys' Pulumi.ali.json
   ```
   不应该有 kubeconfig

## 成功标准

✅ **问题1已修复**：
- 第二次 `pulumi up` 不会创建新 nodepool
- 日志显示 "✓ Node pool already exists"

✅ **问题2已修复**：
- `pulumi stack output` 没有 kubeconfig
- state 文件中没有 kubeconfig
- 只有 `ragflow-k8s-cluster-id` 输出
