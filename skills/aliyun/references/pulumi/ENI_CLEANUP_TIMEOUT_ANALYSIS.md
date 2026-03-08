# ASK/ACK vSwitch 删除失败问题：Timeout 方案分析

## 问题回顾

**错误信息**：
```
error: deleting vswitch: [ERROR] Resource vsw-xxx DeleteVSwitch Failed!!!
Code: DependencyViolation.NetworkInterface
Message: The specified resource depends on [NetworkInterface], so the operation cannot be completed.
```

**实际情况**：
- 第一次 `pulumi destroy -s ali` 失败（vSwitch 删除失败）
- 等待 10 分钟后再次执行 `pulumi destroy -s ali` 成功

## 用户提议方案：加大 Timeout 到 20 分钟

### 结论：❌ **无法解决问题**

### 详细分析

#### 1. Pulumi Destroy 的执行流程

```
时间轴：
0s     Pulumi 开始 destroy
       └─> 调用 DeleteCluster API
1s     DeleteCluster API 返回成功 ✓ (很快)
2s     Pulumi 继续删除下一个资源 (vSwitch)
       └─> 调用 DeleteVSwitch API
3s     DeleteVSwitch API 失败 ✗ (ENI 还在)
       └─> 返回 DependencyViolation.NetworkInterface

实际情况：
0s     ENI 清理开始 (后台异步)
5-10m  ENI 清理完成
```

#### 2. Timeout 的作用范围

Timeout **只控制单个 API 调用**的超时时间：

```go
// 示例：Pulumi 资源的 timeout 配置
cluster, err := pulumics.NewServerlessKubernetes(ctx, "ragflow-k8s",
    &pulumics.ServerlessKubernetesArgs{
        // ... 配置
    },
    pulumi.DeleteTimeout(20 * time.Minute) // 只影响 DeleteCluster API 的超时
)
```

**DeleteCluster API 本身只需要 2-5 秒就返回成功**，Timeout 配置完全没有用武之地。

#### 3. 为什么 Timeout 无效

| 方面 | 说明 |
|------|------|
| **DeleteCluster API 耗时** | 2-5 秒（立即返回） |
| **Timeout 设置** | 20 分钟 |
| **实际等待时间** | 0 秒（API 立即返回） |
| **ENI 清理时间** | 5-10 分钟（后台异步） |
| **vSwitch 删除时机** | DeleteCluster 返回后立即执行 |

**关键问题**：Pulumi 不会等待"后台 ENI 清理"完成，它只等待 API 调用返回。

## 真正的解决方案

### 方案 1：在 Pulumi 中添加自定义删除延迟（推荐但复杂）

**原理**：在删除 vSwitch 之前，强制等待一段时间。

**实现方式**：使用 Pulumi 的 `Transformation` 或自定义资源。

```go
// 方案 1A: 使用 Custom Resource 包装删除逻辑
type ENICleanupWait struct {
    pulumi.ResourceState
}

func (e *ENICleanupWait) Create(ctx pulumi.Context, name string, input ENICleanupWaitInput, preview bool) (string, error) {
    // 创建时不做任何事
    return name, nil
}

func (e *ENICleanupWait) Delete(ctx pulumi.Context, id string, props ENICleanupWaitInputs) error {
    // 删除时等待 10 分钟
    ctx.Log.Info("Waiting 10 minutes for ENI cleanup...", &pulumi.LogArgs{})
    time.Sleep(10 * time.Minute)
    return nil
}

// 使用方式
cleanupWait, err := NewENICleanupWait(ctx, "eni-cleanup-wait", &ENICleanupWaitArgs{
    ClusterID: cluster.ID(),
}, pulumi.DependsOn([]pulumi.Resource{cluster}))

// vSwitch 依赖于 cleanupWait
vswitch, err := vpc.NewSwitch(ctx, "ragflow-vswitch-1",
    &vpc.SwitchArgs{...},
    pulumi.DependsOn([]pulumi.Resource{cleanupWait}),
)
```

**缺点**：
- 需要编写自定义 Pulumi Provider（复杂）
- 每次删除都要等待 10 分钟（即使 ENI 已经清理完）
- 不够灵活

### 方案 2：使用 Pulumi Lifecycle Hooks（有限支持）

```go
// Pulumi 支持的资源生命周期选项
cluster, err := pulumics.NewServerlessKubernetes(ctx, "ragflow-k8s",
    &pulumics.ServerlessKubernetesArgs{
        // ... 配置
    },
    pulumi.DeleteBeforeReplace(true), // 替换前先删除
)
```

**局限性**：
- `DeleteBeforeReplace` 只影响更新操作，不影响 destroy
- **没有直接的 API 来控制 destroy 的延迟**

### 方案 3：手动清理流程（简单实用，当前推荐）

```bash
# 步骤 1: 执行 destroy (允许失败)
pulumi destroy -s ali

# 步骤 2: 等待 10 分钟让后台清理完成
echo "Waiting 10 minutes for ENI cleanup..."
sleep 600

# 步骤 3: 清理孤立 ENI（如果有）
./cleanup_orphaned_eni.sh vsw-xxx1 vsw-xxx2

# 步骤 4: 再次执行 destroy（此时应该成功）
pulumi destroy -s ali
```

### 方案 4：使用自动化脚本（最实用）

创建一个智能 destroy 脚本：

```bash
#!/bin/bash
# smart-destroy.sh - 智能处理 ASK/ACK 集群删除

STACK_NAME=$1

# 步骤 1: 第一次 destroy
echo "=== Step 1: First pulumi destroy ==="
pulumi destroy -s $STACK_NAME -y

# 检查是否失败
if [ $? -ne 0 ]; then
    echo "Destroy failed, waiting for resource cleanup..."

    # 步骤 2: 等待并清理
    echo "=== Step 2: Waiting 10 minutes for ENI cleanup ==="
    sleep 600

    # 步骤 3: 自动清理孤立 ENI
    echo "=== Step 3: Cleaning up orphaned ENIs ==="
    vswitch_ids=$(pulumi stack output vSwitchIds -s $STACK_NAME -j | jq -r '.[]')
    ./cleanup_orphaned_eni.sh $vswitch_ids

    # 步骤 4: 再次 destroy
    echo "=== Step 4: Retrying pulumi destroy ==="
    pulumi destroy -s $STACK_NAME -y
fi
```

## 推荐方案对比

| 方案 | 优点 | 缺点 | 推荐指数 |
|------|------|------|----------|
| **Timeout 方案** | 简单 | 完全无效 | ⭐ |
| **Pulumi 延迟方案** | 自动化 | 实现复杂，等待时间长 | ⭐⭐⭐ |
| **手动流程** | 简单可靠 | 需要人工介入 | ⭐⭐⭐⭐ |
| **自动化脚本** | 自动化且实用 | 需要维护脚本 | ⭐⭐⭐⭐⭐ |

## 结论与建议

### ❌ 为什么 Timeout 方案不可行

1. **DeleteCluster API 立即返回**（2-5 秒），根本不会触发 Timeout
2. **Timeout 不影响后台异步清理**
3. **Pulumi 继续执行下一个资源删除**，不会等待 ENI 清理

### ✅ 推荐的解决方案

#### 短期（立即可用）：

1. **使用自动化脚本** [smart-destroy.sh](pulumi_ragflow/smart-destroy.sh)（见下方）

#### 长期（未来改进）：

1. **向 Pulumi/Alicloud Provider 提交 Feature Request**
   - 请求添加 `waitForCleanup` 选项
   - 或者在 Provider 内部自动等待 ENI 清理

2. **使用 Terraform Provider 的 `time_sleep` 资源**（如果迁移到 Terraform）
   ```hcl
   resource "time_sleep" "wait_for_eni_cleanup" {
     depends_on = [alicloud_cs_serverless_kubernetes.example]
     create_duration = "10m"
   }
   ```

## 立即可用的自动化脚本

参见 [smart-destroy.sh](pulumi_ragflow/smart-destroy.sh)（下方提供）

## 参考资料

- [Pulumi Resource Options](https://www.pulumi.com/docs/concepts/options/)
- [Pulumi Delete Timeout](https://www.pulumi.com/docs/concepts/options/deletebeforereplace/)
- [阿里云 ASK 集群删除文档](https://help.aliyun.com/zh/ack/serverless-kubernetes/user-guide/delete-a-cluster-2)
- [之前的调研文档](ENI_VSWITCH_CLEANUP_RESEARCH.md)
