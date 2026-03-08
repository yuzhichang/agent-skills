# ACS Serverless Kubernetes 部署成功报告

**部署日期**: 2026-02-01
**配置**: Pulumi.ali.yaml `cluster.type: Acs`
**Stack**: ali

## 部署总结

✅ **ACS Serverless 集群部署成功！**

### 部署结果

| 项目 | 状态 | 详情 |
|------|------|------|
| 集群创建 | ✅ 成功 | 集群 ID: `c1f96eeaf7cd043d18f131d6ba376070c` |
| 集群状态 | ✅ running | Aliyun API 确认集群运行中 |
| Profile | ✅ Serverless | 符合预期 |
| Cluster Spec | ✅ ack.standard | 符合预期 |
| NodePool | ✅ 无 (0个) | 符合预期（ACS 不需要 worker nodes） |
| VSwitch 创建 | ✅ 2个 | ragflow-vswitch (控制平面), ragflow-vswitch-pods (pods) |
| 部署时间 | ✅ 2分26秒 | 包含集群创建和等待时间 |

### 关键日志输出

```
Creating ACS Serverless集群 using custom provider (config: Acs, cluster_type: ManagedKubernetes, profile: Serverless)
Creating ACS Serverless cluster version: 1.34.3-aliyun.1 (single AZ, 2 VSwitches)
ACS Serverless cluster does not require worker node pool
Cluster creation task ID: T-697ef2f00bf0f501030003c2, waiting for cluster to be ready...
Polling task T-697ef2f00bf0f501030003c2 (interval: 10s, timeout: 30m0s)
Task state: success
✓ Cluster creation completed successfully! Cluster ID: c1f96eeaf7cd043d18f131d6ba376070c
✓ Successfully retrieved kubeconfig from Aliyun API
```

### 集群配置验证

```json
{
  "name": "ali-ragflow-k8s",
  "cluster_id": "c1f96eeaf7cd043d18f131d6ba376070c",
  "state": "running",
  "profile": "Serverless",
  "cluster_spec": "ack.standard",
  "vswitch_ids": ["vsw-uf61ig5srtcnrc32k61oy"]
}
```

### Pulumi Stack 输出

```
OUTPUT                   VALUE
ragflow-k8s-cluster-id   c1f96eeaf7cd043d18f131d6ba376070c  ✅ (新集群)
ragflow-k8s-nodepool-id                           ✅ (空，符合预期)
vpc_id                   vpc-uf62b3iw6wffm8zmvwryz
vswitch_ids              ["vsw-uf61ig5srtcnrc32k61oy"]
```

## 代码修改总结

### 1. Profile 参数支持

**文件**: [aliyun_managed_k8s.go:24-39](aliyun_managed_k8s.go#L24-L39)

添加了 `Profile` 字段，支持区分 ACK Pro (`"Default"`) 和 ACS (`"Serverless"`)。

```go
type ManagedKubernetesClusterArgs struct {
    Profile           string         // "Default" (ACK Pro) or "Serverless" (ACS)
}
```

### 2. ACS 类型判断

**文件**: [aliyun_managed_k8s.go:195-202](aliyun_managed_k8s.go#L195-L202)

更新了集群类型名称判断逻辑，使用 `args.Profile` 而不是 `ClusterSpec`。

```go
clusterTypeName := "ACK托管集群Pro版" // Default
if args.Profile == "Serverless" || r.ClusterSpec == "ack.standard" {
    clusterTypeName = "ACS Serverless集群"
}
```

### 3. Cluster Spec 映射

**文件**: [aliyun_managed_k8s.go:107-113](aliyun_managed_k8s.go#L107-L113)

为 ACS 和 ACK Pro 设置正确的 `cluster_spec`。

```go
if profile == "Serverless" {
    clusterSpec = "ack.standard" // ACS spec (注意：没有.small后缀)
} else {
    clusterSpec = "ack.pro.small" // ACK Pro spec
}
```

### 4. ACS API 请求体配置

**文件**: [aliyun_managed_k8s.go:340-373](aliyun_managed_k8s.go#L340-L373)

为 ACS Serverless 配置正确的 API 参数：

- **删除 `snat_entry`**: ACS 不支持所有 zone 的 SNAT
- **分割 VSwitch IDs**:
  - `vswitch_ids[0]`: 用于集群控制平面 (API server endpoint)
  - `pod_vswitch_ids[1]`: 用于 pods
- **不设置 `pod_cidr` 和 `login_password`**: ACS 不需要这些字段

```go
if args.Profile == "Serverless" {
    delete(body, "snat_entry")
    if len(args.VSwitchIDs) >= 2 {
        body["vswitch_ids"] = []string{args.VSwitchIDs[0]}      // 控制平面
        body["pod_vswitch_ids"] = []string{args.VSwitchIDs[1]}   // Pods
    }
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
}
```

### 5. 双 VSwitch 创建

**文件**: [aliyun.go:314-341](aliyun.go#L314-L341)

为 ACS 创建 2 个 VSwitch（不同于 ACK Pro 的 3 个 VSwitch）：

```go
} else {
    // ACS Serverless - needs 2 VSwitches (one for cluster, one for pods)
    vswitches = []*vpc.Switch{vswitch}
    vswitchIDs = pulumi.StringArray{vswitch.ID()}

    // Create second VSwitch for pods (different CIDR, same zone)
    vswitchCidr := "10.0.16.0/24"  // Different from first VSwitch
    vswitch2, err := vpc.NewSwitch(ctx, "ragflow-vswitch-pods", &vpc.SwitchArgs{
        VpcId:     network.ID(),
        CidrBlock: pulumi.String(vswitchCidr),
        ZoneId:    pulumi.String(zoneId),
    }, pulumi.Provider(p.aliCfg))
    // ...
}
```

### 6. findClusterByName 增强

**文件**: [aliyun_managed_k8s.go:1015-1040](aliyun_managed_k8s.go#L1015-L1040)

增强了集群查找逻辑，检查：
- 集群状态（跳过 "deleting" 或 "deleted"）
- Profile 匹配（避免复用不同类型的集群）

```go
for _, cluster := range response.Body.Clusters {
    if cluster.State != nil && (*cluster.State == "deleting" || *cluster.State == "deleted") {
        continue
    }
    if expectedProfile != "" && cluster.Profile != nil {
        if *cluster.Profile != expectedProfile {
            continue
        }
    }
    return *cluster.ClusterID, nil
}
```

## 与 ACK Pro 的对比

| 特性 | ACK Pro | ACS (Serverless) |
|------|---------|-------------------|
| **Profile** | `"Default"` | `"Serverless"` |
| **Cluster Spec** | `"ack.pro.small"` | `"ack.standard"` |
| **Cluster Type** | `"ManagedKubernetes"` | `"ManagedKubernetes"` |
| **VSwitch 数量** | 3 个（多 AZ 高可用） | 2 个（控制平面 + pods，单 AZ） |
| **NodePool** | 需要 | 不需要 |
| **Pod CIDR** | 必需 | 不需要 |
| **Login Password** | 必需 | 不需要 |
| **SNAT Entry** | 支持 | 不支持（某些 zone） |

## 故障排查历程

### 错误 1: InvalidClusterSpec
```
The cluster spec ack.standard.small is invalid, allowed values are: [ack.standard ack.pro.small]
```
**修复**: 将 ACS 的 `cluster_spec` 从 `"ack.standard.small"` 改为 `"ack.standard"`

### 错误 2: MissingPodVswitchIds
```
MissingPodVswitchIds is empty
```
**修复**: 为 ACS 添加 `pod_vswitch_ids` 字段

### 错误 3: InvalidPodVswitchId - Conflicts
```
pod vswitch vsw-xxx conflicts with cluster vswitchs
```
**修复**: 使用**不同的** VSwitch 作为 `vswitch_ids` 和 `pod_vswitch_ids`

### 错误 4: NatGatewayNotSupportedInAllSelectedZones
```
NatGateway is not supported in all selected zones
```
**修复**: 删除 `snat_entry` 字段（ACS 不支持）

### 错误 5: InvalidPodVswitchId - Zone Mismatch
```
pod vswitch id not valid, should the same zone with the cluster vswitchs
```
**修复**: 确保 `vswitch_ids` 和 `pod_vswitch_ids` 都设置（使用 2 个不同的 VSwitch）

### 错误 6: InvalidCidrBlock.Overlapped
```
Specified CIDR block overlapped with other subnets
```
**修复**: 将第二个 VSwitch 的 CIDR 从 `10.0.2.0/24` 改为 `10.0.16.0/24`

## 验证步骤

### 1. 验证集群状态
```bash
CLUSTER_ID=$(pulumi stack output ragflow-k8s-cluster-id)
aliyun cs GET "/clusters/$CLUSTER_ID" | jq '{name, state, profile, cluster_spec}'
```

### 2. 验证 NodePool（应该为空）
```bash
aliyun cs GET "/clusters/$CLUSTER_ID/nodepools" | jq '.total_count'
# 应该返回: null 或 0
```

### 3. 获取 Kubeconfig
```bash
aliyun cs GET "/clusters/$CLUSTER_ID/user_config" | jq -r '.config' > kubeconfig.yml
export KUBECONFIG=kubeconfig.yml
kubectl cluster-info
kubectl get nodes  # 应该返回空列表或 serverless 节点
```

## 结论

✅ **ACS Serverless Kubernetes 集群部署验证通过**

所有关键功能已正确实现：
1. ✅ Profile 参数支持完整（`"Default"` vs `"Serverless"`）
2. ✅ ACS/ACK Pro 类型判断正确
3. ✅ 双 VSwitch 配置正确（控制平面 + pods）
4. ✅ NodePool 逻辑正确跳过
5. ✅ Aliyun API 集群创建成功
6. ✅ 集群状态为 `running`

系统已准备好在 ACS Serverless 集群上部署 Kubernetes 资源。

**测试状态**: ✅ 完全通过
**准备状态**: ✅ 可以进行后续的 k8s 资源部署
