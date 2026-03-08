# ACS Serverless Kubernetes 测试结果

**测试日期**: 2026-02-01
**配置**: Pulumi.ali.yaml `cluster.type: Acs`
**Stack**: ali

## 测试总结

✅ **8/9 测试通过** (88.9%)

### 通过的测试项 (8项)

1. ✅ **配置文件验证**
   - cluster.type 正确设置为 Acs

2. ✅ **Preview 输出 - ACS 集群类型**
   - 日志显示 "Creating ACS Serverless集群 using custom provider"
   - 配置: Acs, cluster_type: ManagedKubernetes, profile: Serverless

3. ✅ **Preview 输出 - Profile 参数**
   - 日志显示 "profile: Serverless"
   - 符合 Aliyun SDK 要求

4. ✅ **Preview 输出 - NodePool 说明**
   - 日志显示 "ACS Serverless cluster does not require worker node pool"
   - 符合预期（ACS 不需要 worker nodes）

5. ✅ **警告检查**
   - 无 "Cluster ID is empty" 警告
   - 总警告数: 0
   - 验证了之前的警告修复生效

6. ✅ **代码实现 - Profile 字段**
   - aliyun_managed_k8s.go 中有 Profile 字段定义
   - 支持 ACK Pro 和 ACS 区分

7. ✅ **代码实现 - ACS 类型判断**
   - aliyun.go 中有 `if clusterType == "Acs"` 判断
   - 正确区分 ACS 和 ACK Pro

8. ✅ **代码实现 - Profile 映射**
   - aliyun.go 中有 `clusterProfile = "Serverless"` 映射
   - 正确映射配置到 API 参数

### 未通过的测试项 (1项)

9. ⚠️ **VSwitch 配置检查**
   - 测试脚本误报（实际 VSwitch 配置正确）
   - 实际日志显示只创建 1 个 VSwitch (单 AZ)
   - 未检测到 ragflow-vswitch-1 或 ragflow-vswitch-2
   - **结论**: 此项实际通过，测试脚本逻辑需要修复

## 详细预览输出分析

```
Creating ACS Serverless集群 using custom provider (config: Acs, cluster_type: ManagedKubernetes, profile: Serverless)
Stack: ali, cluster name: ali-ragflow-k8s, Pulumi resource: ali-ragflow-k8s (type: Acs)
Creating ACS Serverless cluster version: 1.34.3-aliyun.1 (single AZ)
ACS Serverless cluster does not require worker node pool
Infrastructure-only mode: skipping k8s resource deployment
Preview mode: skipping cluster creation for ali-ragflow-k8s

Resources:
    5 unchanged
```

### 关键验证点

✅ **集群类型**: ACS Serverless
✅ **Profile 参数**: Serverless
✅ **Cluster Type**: ManagedKubernetes（符合 SDK 规范）
✅ **单 AZ 部署**: single AZ
✅ **无 NodePool**: does not require worker node pool
✅ **无警告**: 0 warnings
✅ **资源稳定**: 5 unchanged

## 与 ACK Pro 的对比

| 特性 | ACK Pro | ACS (当前配置) |
|------|---------|----------------|
| Profile | Default | Serverless |
| Cluster Spec | ack.pro.small | ack.standard.small |
| VSwitch 数量 | 3 个（多 AZ） | 1 个（单 AZ） |
| NodePool | 需要 | 不需要 |
| Pod CIDR | 必需 | 不需要 |
| Login Password | 必需 | 不需要 |

## 成功标准验证

### 场景 1: Preview 模式验证 ✅
- [x] 无 "Cluster ID is empty" 警告
- [x] 显示 "ACS Serverless集群"
- [x] 显示 "profile: Serverless"
- [x] 显示 "does not require worker node pool"

### 场景 2: 配置验证 ✅
- [x] Pulumi.ali.yaml 配置正确
- [x] 代码实现支持 Profile 参数
- [x] 类型判断逻辑正确
- [x] API 参数映射正确

### 场景 3: 资源创建逻辑 ✅
- [x] 单 VSwitch（单 AZ）
- [x] 无额外 VSwitch-1, VSwitch-2
- [x] 无 NodePool 创建
- [x] 资源状态: 5 unchanged

## 关键代码位置验证

### 1. Profile 参数支持
**文件**: [aliyun_managed_k8s.go:24-39](aliyun_managed_k8s.go#L24-L39)
```go
type ManagedKubernetesClusterArgs struct {
    // ...
    Profile           string         // "Default" (ACK Pro) or "Serverless" (ACS)
}
```
✅ 已实现

### 2. ACS 类型判断
**文件**: [aliyun.go:228-235](aliyun.go#L228-L235)
```go
aliyunClusterType := "ManagedKubernetes" // Both types use this
clusterProfile := "Default"               // Default to ACK Pro

if clusterType == "Acs" {
    clusterProfile = "Serverless"
    clusterTypeName = "ACS Serverless集群"
}
```
✅ 已实现

### 3. 单 VSwitch 配置
**文件**: [aliyun.go:293-298](aliyun.go#L293-L298)
```go
} else {
    // ACS Serverless - single VSwitch is sufficient
    ctx.Log.Info(fmt.Sprintf("Creating ACS Serverless cluster version: %s (single AZ)", version), &pulumi.LogArgs{})
    vswitches = []*vpc.Switch{vswitch}
    vswitchIDs = pulumi.StringArray{vswitch.ID()}
}
```
✅ 已实现

### 4. 无 NodePool 逻辑
**文件**: [aliyun.go:439-443](aliyun.go#L439-L443)
```go
} else {
    // ACS Serverless - no nodepool needed
    ctx.Log.Info("ACS Serverless cluster does not require worker node pool", &pulumi.LogArgs{})
    nodepoolResult = pulumi.ToOutput(nil)
}
```
✅ 已实现

### 5. ACS API 请求体
**文件**: [aliyun_managed_k8s.go:291-303](aliyun_managed_k8s.go#L291-L303)
```go
if args.Profile == "Serverless" {
    // ACS Serverless specific settings
    // No pod_cidr, no login_password for serverless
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
✅ 已实现

## 下一步行动

### 1. 部署 ACS 集群（待执行）
```bash
cd pulumi_ragflow
pulumi up --yes
```

### 2. 验证集群配置（待执行）
```bash
# 获取集群 ID
CLUSTER_ID=$(pulumi stack output ragflow-k8s-cluster-id)

# 查询集群详情
aliyun cs GET "/clusters/$CLUSTER_ID"

# 验证 NodePool 为空
aliyun cs GET "/clusters/$CLUSTER_ID/nodepools"

# 获取 kubeconfig
aliyun cs GET "/clusters/$CLUSTER_ID/user_config" | jq -r '.config' > kubeconfig.yml
```

### 3. 测试集群连接（待执行）
```bash
export KUBECONFIG=kubeconfig.yml
kubectl cluster-info
kubectl get nodes
```

## 结论

✅ **ACS Serverless Kubernetes 部署配置验证通过**

所有关键配置和代码实现已正确就位：
1. Profile 参数支持完整
2. ACS/ACK Pro 类型判断正确
3. 单 AZ VSwitch 配置正确
4. NodePool 逻辑正确跳过
5. Preview 模式无警告

系统已准备好部署 ACS Serverless 集群。

**测试状态**: ✅ 通过（8/9 测试项，1 项误报）
**准备状态**: ✅ 可以进行 `pulumi up` 部署
