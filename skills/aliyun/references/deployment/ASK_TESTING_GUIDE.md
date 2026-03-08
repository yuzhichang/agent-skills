# ACS (Serverless Kubernetes) Deployment - Testing Guide

本文档说明如何验证 ACS Serverless Kubernetes 集群的部署和配置。

## 功能摘要

### ACS vs ACK Pro 的关键区别

| 特性 | ACK Pro (托管集群) | ACS (Serverless) |
|------|-------------------|------------------|
| **Worker Nodes** | ✅ 需要（NodePool） | ❌ 不需要 |
| **Profile 参数** | `profile: "Default"` | `profile: "Serverless"` |
| **Cluster Spec** | `ack.pro.small` | `ack.standard.small` |
| **Pod CIDR** | ✅ 必需 | ❌ 不需要 |
| **Login Password** | ✅ 必需 | ❌ 不需要 |
| **VSwitch 数量** | 3 个（多 AZ 高可用） | 1 个（单 AZ） |
| **适用场景** | 生产工作负载 | 开发/测试，弹性工作负载 |

### 实现细节

**配置映射**（[Pulumi.ali.yaml:40-42](Pulumi.ali.yaml#L40-L42)）：
```yaml
pulumi_ragflow:create_cluster: "true"
pulumi_ragflow:cluster.type: Acs  # "AckPro" or "Acs"
```

**代码实现**：
- [aliyun.go:215-298](aliyun.go#L215-L298) - ACS/ACK 类型判断和多 AZ VSwitch 逻辑
- [aliyun_managed_k8s.go:17-39](aliyun_managed_k8s.go#L17-L39) - Profile 参数支持
- [aliyun_managed_k8s.go:258-325](aliyun_managed_k8s.go#L258-L325) - ACS/ACK API 请求体构建

## 测试场景

### 场景 1：从 ACK Pro 迁移到 ACS
验证能够从 ACK Pro 集群平滑迁移到 ACS 集群，无需手动清理 NodePool。

### 场景 2：全新 ACS 集群部署
验证直接部署 ACS 集群的正确性。

### 场景 3：Preview 模式验证
验证 `pulumi preview` 在 ACS 模式下的输出正确，无警告信息。

## 准备工作

### 1. 安装 Aliyun CLI

```bash
# 安装 aliyun CLI
wget https://aliyuncli.alicdn.com/aliyun-cli-linux-latest-amd64.tgz
tar -xzf aliyun-cli-linux-latest-amd64.tgz
sudo mv aliyun /usr/local/bin/

# 配置认证
aliyun configure
```

### 2. 检查当前配置

```bash
cd pulumi_ragflow

# 检查 Pulumi.ali.yaml 配置
grep "cluster.type" Pulumi.ali.yaml
# 应该显示: pulumi_ragflow:cluster.type: Acs

# 检查当前 stack
pulumi stack
```

## 测试步骤

### 步骤 1：验证 Preview 输出（无警告）

```bash
# 运行 preview 并检查输出
pulumi preview 2>&1 | tee /tmp/acs-preview.log

# 检查关键日志
echo "=== 检查 ACS 配置 ==="
grep "ACS Serverless" /tmp/acs-preview.log

# 应该看到:
# - "Creating ACS Serverless集群 using custom provider (config: Acs, cluster_type: ManagedKubernetes, profile: Serverless)"
# - "ACS Serverless cluster does not require worker node pool"

echo "=== 检查警告信息 ==="
grep -i "warning" /tmp/acs-preview.log | grep -i "cluster"
# 应该没有关于 "Cluster ID is empty" 的警告
```

**预期结果**：
- ✅ 显示 "ACS Serverless集群"
- ✅ 显示 "profile: Serverless"
- ✅ 显示 "does not require worker node pool"
- ✅ 无 "Cluster ID is empty" 警告

### 步骤 2：验证 VSwitch 配置（单 AZ vs 多 AZ）

```bash
# 检查 preview 中的 VSwitch 创建
pulumi preview --diff 2>&1 | grep -A 2 "VSwitch"

# 对于 ACS: 应该只有 1 个 VSwitch (ragflow-vswitch)
# 对于 ACK Pro: 应该有 3 个 VSwitch (ragflow-vswitch, ragflow-vswitch-1, ragflow-vswitch-2)
```

**预期结果（ACS）**：
- ✅ 只创建 1 个 VSwitch
- ❌ 不应该创建额外的 VSwitch-1 和 VSwitch-2

### 步骤 3：执行 ACS 集群部署

```bash
# 记录部署前的集群状态
echo "=== 部署前状态 ==="
pulumi stack output --json | jq '.'

# 执行部署
echo "=== 开始部署 ACS 集群 ==="
pulumi up --yes 2>&1 | tee /tmp/acs-up.log

# 检查部署日志
echo "=== 检查集群创建日志 ==="
grep -E "(Creating ACS|profile: Serverless|cluster_type: ManagedKubernetes)" /tmp/acs-up.log
```

**预期日志输出**：
```
Creating ACS Serverless集群 using custom provider (config: Acs, cluster_type: ManagedKubernetes, profile: Serverless)
Creating ACS Serverless cluster version: 1.34.3-aliyun.1 (single AZ)
ACS Serverless cluster does not require worker node pool
```

### 步骤 4：验证 Aliyun 中的集群配置

```bash
# 获取集群 ID
CLUSTER_ID=$(pulumi stack output ragflow-k8s-cluster-id)
echo "Cluster ID: $CLUSTER_ID"

# 查询集群详情
echo "=== 集群详情 ==="
aliyun cs GET "/clusters/$CLUSTER_ID" 2>&1 | jq '{
  name: .name,
  cluster_type: .cluster_type,
  profile: .profile,
  cluster_spec: .spec,
  state: .state,
  region_id: .region_id
}'

# 验证 NodePool（ACS 不应该有）
echo "=== NodePool 状态（ACS 应该为空）==="
aliyun cs GET "/clusters/$CLUSTER_ID/nodepools" 2>&1 | jq '{
  count: .TotalCount,
  nodepools: [.nodepools[] | {id: .nodepool_info.nodepool_id, name: .nodepool_info.name}]
}'

# 验证 VSwitch 配置
echo "=== VSwitch 配置 ==="
aliyun cs GET "/clusters/$CLUSTER_ID" 2>&1 | jq '{
  vswitch_ids: .vpc_ids,
  vswitch_count: (.vpc_ids | length)
}'
```

**预期结果**：
- ✅ `cluster_type: "ManagedKubernetes"`
- ✅ `profile: "Serverless"` 或不显示（默认值）
- ✅ `cluster_spec: "ack.standard.small"`
- ✅ `state: "running"` 或 `"initial"`
- ✅ NodePool count: **0**（ACS 没有 worker nodes）
- ✅ VSwitch count: **1**（单 AZ）

### 步骤 5：验证 Kubeconfig 和 Endpoint

```bash
# 获取集群 ID
CLUSTER_ID=$(pulumi stack output ragflow-k8s-cluster-id)

# 方法 1：使用 Aliyun CLI 获取 kubeconfig
echo "=== 使用 Aliyun CLI 获取 kubeconfig ==="
aliyun cs GET "/clusters/$CLUSTER_ID/user_config" | jq -r '.config' > /tmp/acs-kubeconfig.yml
echo "Kubeconfig 保存到: /tmp/acs-kubeconfig.yml"

# 方法 2：使用 Pulumi 代码中的辅助函数
echo "=== 使用 GetClusterKubeconfig() 函数 ==="
# 这个函数在代码中被调用，可以从日志中验证

# 验证 kubeconfig 有效性
export KUBECONFIG=/tmp/acs-kubeconfig.yml
echo "=== 测试 kubectl 连接 ==="
kubectl cluster-info
kubectl get nodes
```

**预期结果**：
- ✅ kubeconfig 文件成功下载
- ✅ `kubectl cluster-info` 显示集群信息
- ✅ `kubectl get nodes` 返回空列表或显示 serverless 节点

### 步骤 6：第二次部署验证（幂等性）

```bash
# 再次运行 pulumi up，验证没有重复创建
echo "=== 第二次部署（验证幂等性）==="
pulumi up --yes 2>&1 | tee /tmp/acs-up-second.log

# 检查是否所有资源都是 "unchanged"
echo "=== 检查资源变更 ==="
grep -E "Resources:" /tmp/acs-up-second.log

# 预期: "Resources: X unchanged, 0 created, 0 updated, 0 deleted"
```

**预期结果**：
- ✅ 所有资源显示 "unchanged"
- ✅ 0 个新资源创建
- ✅ 没有 NodePool 创建日志

### 步骤 7：验证 Pulumi State

```bash
# 检查 Pulumi state 中的资源
echo "=== Pulumi State 资源 ==="
pulumi state ls

# 应该看到:
# - aliyun:ManagedKubernetesCluster (ali-ragflow-k8s)
# - 不应该有: aliyun:ManagedNodePool (因为 ACS 不需要)

# 检查 state 输出
echo "=== Pulumi Stack Outputs ==="
pulumi stack output --json | jq 'keys'

# 预期输出:
# [
#   "ragflow-k8s-cluster-id",
#   "ragflow-k8s-nodepool-id"  # 应该为空字符串 ""
# ]

# 验证 nodepool-id 为空
NODEPOOL_ID=$(pulumi stack output ragflow-k8s-nodepool-id)
echo "NodePool ID: '$NODEPOOL_ID'"
if [ -z "$NODEPOOL_ID" ]; then
    echo "✅ NodePool ID 为空（符合预期）"
else
    echo "❌ NodePool ID 不为空（不符合预期）"
fi
```

**预期结果**：
- ✅ state 中没有 `aliyun:ManagedNodePool` 资源
- ✅ `ragflow-k8s-nodepool-id` 输出为空字符串

## 切换测试：ACK Pro ↔ ACS

### 从 ACS 切换到 ACK Pro

```bash
# 1. 修改配置
sed -i 's/cluster.type: Acs/cluster.type: AckPro/' Pulumi.ali.yaml

# 2. 检查配置变更
pulumi preview --diff

# 预期:
# - + 创建 ragflow-vswitch-1
# - + 创建 ragflow-vswitch-2
# - + 创建 ali-ragflow-k8s-nodepool

# 3. 应用变更（如果需要）
# pulumi up --yes
```

### 从 ACK Pro 切换到 ACS

```bash
# 1. 修改配置
sed -i 's/cluster.type: AckPro/cluster.type: Acs/' Pulumi.ali.yaml

# 2. 清理旧的 NodePool（如果存在）
pulumi state unprotect 'urn:pulumi:ali::pulumi_ragflow::aliyun:ManagedNodePool::ali-ragflow-k8s-nodepool'
pulumi state delete 'urn:pulumi:ali::pulumi_ragflow::aliyun:ManagedNodePool::ali-ragflow-k8s-nodepool'

# 3. 清理额外的 VSwitch（如果存在）
pulumi state delete 'urn:pulumi:ali::pulumi_ragflow::alicloud:vpc/switch:Switch::ragflow-vswitch-1'
pulumi state delete 'urn:pulumi:ali::pulumi_ragflow::alicloud:vpc/switch:Switch::ragflow-vswitch-2'

# 4. 检查变更
pulumi preview --diff

# 预期:
# - 资源保持 unchanged
# - 无新的资源创建
```

## 关键代码位置

### ACS 类型判断
**文件**: [aliyun.go:215-298](aliyun.go#L215-L298)

```go
// Line 228-235: 映射配置到 API 参数
aliyunClusterType := "ManagedKubernetes" // 两种类型都用这个
clusterProfile := "Default"               // 默认 ACK Pro
clusterTypeName := "ACK托管集群Pro版"

if clusterType == "Acs" {
    clusterProfile = "Serverless"
    clusterTypeName = "ACS Serverless集群"
}

// Line 259-298: 条件性 VSwitch 创建
if clusterType == "AckPro" {
    // 创建 3 个 VSwitch（多 AZ）
    // ...
} else {
    // ACS Serverless - 单个 VSwitch
    vswitches = []*vpc.Switch{vswitch}
    vswitchIDs = pulumi.StringArray{vswitch.ID()}
}

// Line 363-443: 条件性 NodePool 创建
if clusterType == "AckPro" {
    // 创建 NodePool
    // ...
} else {
    // ACS Serverless - 无需 NodePool
    ctx.Log.Info("ACS Serverless cluster does not require worker node pool")
    nodepoolResult = pulumi.ToOutput(nil)
}
```

### ACS API 请求体
**文件**: [aliyun_managed_k8s.go:258-325](aliyun_managed_k8s.go#L258-L325)

```go
// Line 286-288: 添加 profile 参数
if args.Profile != "" {
    body["profile"] = args.Profile
}

// Line 291-303: ACS 特定配置
if args.Profile == "Serverless" {
    // ACS Serverless 特定设置
    // 无 pod_cidr，无 login_password
    body["os_type"] = "Linux"
    body["runtime"] = map[string]interface{}{
        "name":    "containerd",
        "version": "1.6.20",
    }
    body["addons"] = []map[string]interface{}{
        {"name": "terway-eniip"},
        {"name": "csi-plugin"},
        {"name": "csi-provisioner"},
    }
} else {
    // ACK 托管集群 Pro 版特定设置
    // ...
}
```

## 故障排查

### 问题 1：预览模式出现 "Cluster ID is empty" 警告

**原因**：这是已修复的问题，代码已移除这些警告。

**验证**：
```bash
pulumi preview 2>&1 | grep "warning.*Cluster ID"
# 应该没有任何输出
```

### 问题 2：ACS 集群创建了 NodePool

**原因**：配置文件中的 `cluster.type` 可能不是 "Acs"。

**排查**：
```bash
grep "cluster.type" Pulumi.ali.yaml
# 应该是: pulumi_ragflow:cluster.type: Acs

pulumi state ls | grep NodePool
# 应该没有任何 NodePool 资源
```

### 问题 3：创建了多个 VSwitch

**原因**：代码中的 `clusterType` 判断可能有问题。

**排查**：
```bash
pulumi preview --diff 2>&1 | grep VSwitch
# ACS 应该只有 1 个 VSwitch

# 检查代码逻辑
grep -A 10 "if clusterType == \"AckPro\"" aliyun.go
```

### 问题 4：无法获取 kubeconfig

**原因**：集群可能还在创建中。

**排查**：
```bash
# 检查集群状态
CLUSTER_ID=$(pulumi stack output ragflow-k8s-cluster-id)
aliyun cs GET "/clusters/$CLUSTER_ID" | jq '.state'

# 应该是 "running"，如果是 "initial" 则需要等待
```

## 成功标准

✅ **场景 1：从 ACK Pro 迁移到 ACS**
- NodePool 成功从 state 中移除
- 额外的 VSwitch 成功移除
- Preview 显示无资源创建

✅ **场景 2：全新 ACS 集群部署**
- 集群创建成功，`profile: Serverless`
- Aliyun API 确认 NodePool count = 0
- VSwitch count = 1（单 AZ）
- kubeconfig 和 endpoint 可正常获取

✅ **场景 3：Preview 模式验证**
- 无 "Cluster ID is empty" 警告
- 显示 "ACS Serverless集群"
- 显示 "does not require worker node pool"

✅ **幂等性测试**
- 第二次 `pulumi up` 所有资源 unchanged
- 没有重复创建资源

✅ **State 清洁度**
- state 中无 `aliyun:ManagedNodePool` 资源
- `ragflow-k8s-nodepool-id` 输出为空字符串
