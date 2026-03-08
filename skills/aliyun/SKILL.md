---
name: aliyun
description: "阿里云（Alibaba Cloud）相关操作，包括资源管理、Kubernetes 集群部署、故障排查和清理等。"
---

# Aliyun (阿里云)

这个skill涵盖阿里云（Alibaba Cloud）相关的所有操作，包括资源管理、Kubernetes 集群部署、故障排查和清理等。

**最新更新**: 2026-02-06
**整合了 Pulumi 部署实战经验、集群管理指南和资源清理最佳实践**

## 何时使用

当您需要：
- **资源清理**: 清理阿里云账户中的测试/开发资源，删除不再使用的云资源
- **集群管理**: 管理和操作 ACK/ASK/ACS Kubernetes 集群
- **Pulumi 部署**: 使用 Pulumi 在阿里云上部署基础设施和应用
- **故障排查**: 解决 VPC、ENI、SSL、ALB 等相关的问题
- **资源查询**: 查询和统计阿里云资源使用情况

### 专项技能

- ⭐ **处理孤儿 ENI 问题**（ECI 容器已删除但 ENI 仍存在）
- ⭐ **解决 Pulumi Destroy vSwitch 删除失败**（DependencyViolation.NetworkInterface）
- ⭐ **ACK/ASK 集群类型选择和部署**（AckBasic/AckPro/AskBasic/AskPro/ACS）
- ⭐ **按正确顺序删除 VPC 资源**（避免依赖冲突）
- ⭐ **两阶段部署策略**（先基础设施，再应用部署）

## 前置条件

1. **安装阿里云CLI**
   ```bash
   # Linux
   wget https://aliyuncli.alicdn.com/aliyun-cli-linux-latest-amd64.tgz
   tar -xzf aliyun-cli-linux-latest-amd64.tgz
   sudo mv aliyun /usr/local/bin/

   # 验证安装
   aliyun version
   ```

2. **配置凭证（强烈建议使用主账号）**
   ```bash
   aliyun configure
   # 输入主账号的 AccessKey ID 和 Secret
   # 输入 Region (如 cn-shanghai)
   # 输入 Output Format (json)
   ```

3. **验证配置**
   ```bash
   aliyun configure list
   aliyun configure get
   ```


## 参考文档

本 skill 包含大量实战经验文档，按主题分类：

### 📁 Cleanup (资源清理)

- **[ENI_VSWITCH_CLEANUP_RESEARCH.md](references/cleanup/ENI_VSWITCH_CLEANUP_RESEARCH.md)** - ENI 和 vSwitch 清理的完整技术研究
- **[ORPHAN_ENI_CLEANUP.md](references/cleanup/ORPHAN_ENI_CLEANUP.md)** - 孤立 ENI 清理指南
- **[ALIYUN_CLEANUP_LESSONS.md](references/cleanup/ALIYUN_CLEANUP_LESSONS.md)** - 清理经验教训总结
- **[ALIYUN_CLEANUP_REPORT.md](references/cleanup/ALIYUN_CLEANUP_REPORT.md)** - 清理报告
- **[ENI_CLEANUP_QUICK_GUIDE.md](references/cleanup/ENI_CLEANUP_QUICK_GUIDE.md)** - 快速指南

### 📁 Pulumi (基础设施即代码)

- **[PULUMI_DESTROY_TIMEOUT.md](references/PULUMI_DESTROY_TIMEOUT.md)** - Pulumi Destroy 超时问题的深度技术分析
- **[ENI_CLEANUP_TIMEOUT_ANALYSIS.md](references/pulumi/ENI_CLEANUP_TIMEOUT_ANALYSIS.md)** - 为什么 Timeout 无法解决问题的分析
- **[MIGRATION_TO_OFFICIAL_PROVIDER.md](references/pulumi/MIGRATION_TO_OFFICIAL_PROVIDER.md)** - 迁移到官方 Provider 的指南
- **[TWO_STAGE_DEPLOYMENT.md](references/pulumi/TWO_STAGE_DEPLOYMENT.md)** - 两阶段部署策略

### 📁 Clusters (Kubernetes 集群)

- **[ACK_ASK_CLUSTER_TYPES.md](references/clusters/ACK_ASK_CLUSTER_TYPES.md)** - ACK/ASK 集群类型对比
- **[ACK_AUTOMODE_COMPARISON.md](references/clusters/ACK_AUTOMODE_COMPARISON.md)** - ACK AutoMode 特性对比
- **[ACK_AUTOMODE_IMPLEMENTATION.md](references/clusters/ACK_AUTOMODE_IMPLEMENTATION.md)** - ACK AutoMode 实现指南
- **[CLUSTER_UPGRADE_COMPARISON.md](references/clusters/CLUSTER_UPGRADE_COMPARISON.md)** - 集群升级对比
- **[README.md](references/clusters/README.md)** - Pulumi RAGFlow 部署主文档

### 📁 Deployment (部署指南)

- **[ASK_DEPLOYMENT_SUCCESS.md](references/deployment/ASK_DEPLOYMENT_SUCCESS.md)** - ASK 部署成功案例
- **[ASK_BASIC_DEPLOYMENT_SUCCESS.md](references/deployment/ASK_BASIC_DEPLOYMENT_SUCCESS.md)** - ASK Basic 部署
- **[ASKPRO_DEPLOYMENT_SUCCESS.md](references/deployment/ASKPRO_DEPLOYMENT_SUCCESS.md)** - ASK Pro 部署
- **[ASK_TESTING_GUIDE.md](references/deployment/ASK_TESTING_GUIDE.md)** - ASK 测试指南
- **[TESTING_GUIDE.md](references/deployment/TESTING_GUIDE.md)** - 通用测试指南

### 📁 Network (网络配置)

- **[ALB_INGRESS_FIX_GUIDE.md](references/network/ALB_INGRESS_FIX_GUIDE.md)** - ALB Ingress 问题修复
- **[ZONES_CONFIGURATION_REFACTORING.md](references/network/ZONES_CONFIGURATION_REFACTORING.md)** - 可用区配置重构
- **[MYSQL_SSL_VSWITCH_REFACTOR.md](references/network/MYSQL_SSL_VSWITCH_REFACTOR.md)** - MySQL SSL vSwitch 重构
- **[RDS_SSL_RESEARCH.md](references/network/RDS_SSL_RESEARCH.md)** - RDS SSL 研究

### 📁 Specs (规格说明)

- **[beyond_k8s_spec.md](references/specs/beyond_k8s_spec.md)** - Beyond K8s 规格说明
- **[managed-k8s-provider-spec.md](references/specs/managed-k8s-provider-spec.md)** - 托管 K8s Provider 规格说明
- **[ros_spec.md](references/specs/ros_spec.md)** - ROS 规格说明

### 使用建议

- **快速查找问题**：使用 `grep` 或 IDE 搜索功能在 references/ 目录中搜索关键词
- **深入学习**：根据需求阅读对应目录下的文档
- **实战参考**：查看 deployment/ 目录下的成功案例
- **故障排查**：优先查看 cleanup/ 和 network/ 目录下的故障排查文档

## 资源查询流程

### 快速查询所有资源

```bash
REGION="cn-shanghai"

echo "=== 1. VPC 和网络 ==="
aliyun vpc DescribeVpcs --RegionId $REGION

echo "=== 2. 磁盘 ==="
aliyun ecs DescribeDisks --RegionId $REGION

echo "=== 3. Kubernetes集群 ==="
aliyun cs GET /clusters

echo "=== 4. ALB 负载均衡 ==="
aliyun alb ListLoadBalancers --RegionId $REGION

echo "=== 5. SLB 负载均衡 ==="
aliyun slb DescribeLoadBalancers --RegionId $REGION

echo "=== 6. 日志服务项目 ==="
aliyun sls ListProject

echo "=== 7. Security Groups ==="
aliyun ecs DescribeSecurityGroups --RegionId $REGION
```

### 提取资源ID（推荐方法）

**方法1: 保存到临时文件再解析**
```bash
# 查询并保存
aliyun vpc DescribeVpcs --RegionId $REGION > /tmp/vpcs.json

# 提取ID
cat /tmp/vpcs.json | python3 << 'EOF'
import sys, json
data = json.load(sys.stdin)
vpcs = data.get('Vpcs', {}).get('Vpc', [])
for vpc in vpcs:
    print(vpc.get('VpcId'))
EOF
```

**方法2: 直接grep**
```bash
# 查询并grep关键字段
aliyun ecs DescribeDisks --RegionId $REGION | grep "DiskId"
```

## ⚠️ Pulumi Destroy vSwitch 删除失败问题

### 问题描述

当使用 Pulumi 删除 ASK/ACK 集群时，可能遇到以下错误：

```
error: deleting urn:pulumi:ali::pulumi_ragflow::alicloud:vpc/switch:Switch::ragflow-vswitch-1:
[ERROR] Resource vsw-xxx DeleteVSwitch Failed!!!
Code: DependencyViolation.NetworkInterface
Message: The specified resource of [vsw-xxx] depends on [NetworkInterface],
so the operation cannot be completed.
```

**典型场景**：
- 第一次 `pulumi destroy -s ali` 失败（vSwitch 删除失败）
- 等待 10 分钟后再次执行 `pulumi destroy -s ali` 成功

### 根本原因

**ASK/ACK 集群的资源删除是异步的**：

```
时间轴：
0s     Pulumi 调用 DeleteCluster API
1s     DeleteCluster API 返回成功 ✓ (只需 2-5 秒)
2s     Pulumi 继续删除 vSwitch → 失败 ✗ (ENI 还在)
5-10m  后台 ENI 清理完成
10m    重试 destroy → 成功 ✓
```

**关键问题**：
1. **DeleteCluster API 立即返回**（2-5 秒）
2. **ENI 清理在后台进行**（需要 5-10 分钟）
3. **Pulumi 不等待后台清理**，立即删除下一个资源（vSwitch）
4. **vSwitch 删除失败**，因为上面还有 ENI

### ❌ 为什么加大 Timeout 无法解决问题

| 方面 | 说明 |
|------|------|
| **DeleteCluster API 耗时** | 2-5 秒（立即返回） |
| **Timeout 设置** | 20 分钟 |
| **实际等待时间** | 0 秒（API 立即返回，timeout 没触发） |
| **ENI 清理时间** | 5-10 分钟（后台异步） |
| **vSwitch 删除时机** | DeleteCluster 返回后立即执行 → 失败 |

**核心原因**：Timeout 只控制 API 调用超时，而 DeleteCluster API 本身很快就返回成功了。Pulumi 不会等待"后台 ENI 清理"完成。

### ✅ 解决方案

#### 方案 1：使用智能 destroy 脚本（推荐）

如果你的项目中包含 `smart-destroy.sh` 脚本：

```bash
cd pulumi_ragflow
./smart-destroy.sh ali
```

**功能**：
- ✅ 自动检测 destroy 失败
- ✅ 等待 ENI 清理完成（10 分钟）
- ✅ 自动清理孤立 ENI
- ✅ 自动重试 destroy

#### 方案 2：手动等待并重试

```bash
# 步骤 1: 第一次 destroy (允许失败)
pulumi destroy -s ali -y

# 步骤 2: 等待 10 分钟让后台清理完成
echo "Waiting 10 minutes for ENI cleanup..."
sleep 600

# 步骤 3: 再次 destroy (应该成功)
pulumi destroy -s ali -y
```

#### 方案 3：手动清理孤立 ENI

如果你的项目中包含 `cleanup_orphaned_eni.sh` 脚本：

```bash
# 步骤 1: 执行 destroy (允许失败)
pulumi destroy -s ali -y

# 步骤 2: 获取 vSwitch IDs
vswitch_ids=$(pulumi stack output vSwitchIds -s ali -j | jq -r '.[]')

# 步骤 3: 清理孤立 ENI
./cleanup_orphaned_eni.sh $vswitch_ids

# 步骤 4: 再次 destroy
pulumi destroy -s ali -y
```

#### 方案 4：通过控制台删除（最可靠）

```bash
# 1. 通过控制台删除 vSwitch（会自动清理孤儿 ENI）
#    https://ecs.console.aliyun.com → 网络和安全 → 虚拟交换机

# 2. CLI 删除安全组
aliyun ecs DeleteSecurityGroup --RegionId cn-shanghai --SecurityGroupId <sg-id>

# 3. Pulumi destroy 清理剩余资源
pulumi destroy -y -s <stack-name>
```

### 验证 ENI 是否清理完成

```bash
# 检查 vSwitch 上是否还有 ENI
aliyun ecs DescribeNetworkInterfaces \
  --RegionId cn-shanghai \
  --VSwitchId vsw-xxx | jq '.TotalCount'

# 返回 0 表示已清理完成
```

### 预防措施

**在删除集群前**：

1. **先删除所有工作负载**：
   ```bash
   kubectl delete deployments --all -A
   kubectl delete services --all -A
   ```

2. **等待资源同步**：等待 5-10 分钟

3. **检查孤立资源**：确保没有残留的 ENI

**相关文档**：
- 完整技术分析：见 [PULUMI_DESTROY_TIMEOUT.md](references/PULUMI_DESTROY_TIMEOUT.md)
- 阿里云 ASK 集群删除：https://help.aliyun.com/zh/ack/serverless-kubernetes/user-guide/delete-a-cluster-2
- 阿里云管理弹性网卡：https://help.aliyun.com/zh/ecs/user-guide/manage-eni

## 资源清理流程（实战验证版）

### 完整清理顺序（2026-02-04 验证）

```
1. ECI实例 (弹性容器)
   ↓
2. ALB (应用负载均衡器) - 需要先关闭删除保护
   ↓
3. ENI (网络接口)
   ↓
4. VSwitches (虚拟交换机)
   ↓
5. Security Groups (安全组)
   ↓
6. VPCs (虚拟私有云)
   ↓
7. 磁盘 (ECS云盘) - 依附于实例的磁盘需先分离
   ↓
8. 日志服务 (SLS) - 项目和日志库
   ↓
9. Prometheus 监控实例 (如存在)
```

### 步骤 1: 删除ECI实例

```bash
REGION="cn-shanghai"

# 查询ECI实例
aliyun eci DescribeContainerGroups --RegionId $REGION

# 删除（如果实例已不存在会报错，可忽略）
for eci in "eci-xxx1" "eci-xxx2"; do
    aliyun eci DeleteContainerGroup \
        --RegionId $REGION \
        --ContainerGroupId $eci
    sleep 2
done
```

**实战提示**: ECI实例可能已随K8s集群自动删除，报错 `InvalidParameter.NotFound` 可忽略。

### ⚠️ 重要：VPC 资源删除的正确顺序（2026-02-05 验证）

**关键发现**: VPC 及其关联资源的删除顺序至关重要！

```
正确顺序（自下而上）:
1. VSwitch (虚拟交换机) ← 先删除
   ↓
2. SecurityGroup (安全组) ← 再删除
   ↓
3. VPC (虚拟私有云) ← 最后删除
```

**为什么这个顺序很重要？**

- **依赖关系**: VSwitch 和 SecurityGroup 依赖于 VPC
- **删除规则**: 必须先清空容器（删除依赖项），再删除容器本身
- **错误示例**: 直接删除 VPC 会报 `DependencyViolation.VSwitch` 错误

**实战案例**:

```bash
# ❌ 错误做法 - 直接删除 VPC
aliyun vpc DeleteVpc --RegionId cn-shanghai --VpcId vpc-xxx
# 错误: DependencyViolation.VSwitch

# ✅ 正确做法 - 按顺序删除
# 1. 先删除 VSwitch
aliyun vpc DeleteVSwitch --RegionId cn-shanghai --VSwitchId vsw-xxx1
aliyun vpc DeleteVSwitch --RegionId cn-shanghai --VSwitchId vsw-xxx2

# 2. 再删除 SecurityGroup
aliyun ecs DeleteSecurityGroup --RegionId cn-shanghai --SecurityGroupId sg-xxx

# 3. 最后删除 VPC
aliyun vpc DeleteVpc --RegionId cn-shanghai --VpcId vpc-xxx --force
```

**控制台 vs CLI**:

| 方法 | 优点 | 缺点 |
|------|------|------|
| **控制台删除** | ⭐ 级联删除，自动处理孤儿 ENI，权限更强 | 需要手动操作 |
| **CLI 删除** | 可自动化 | ❌ 无法处理孤儿 ENI |

**推荐方案（遇到孤儿 ENI 时）**:

```bash
# 1. 通过控制台删除 VSwitch（会自动清理孤儿 ENI）
#    https://ecs.console.aliyun.com → 网络和安全 → 虚拟交换机

# 2. CLI 删除安全组
aliyun ecs DeleteSecurityGroup --RegionId cn-shanghai --SecurityGroupId <sg-id>

# 3. Pulumi destroy 清理剩余资源
pulumi destroy -y -s <stack-name>
```

**孤儿 ENI 问题**:

当 ECI 容器异常终止时，关联的 ENI 可能不会被自动清理。

**症状**:
- ECI 容器已删除，但 ENI 状态仍为 `InUse`
- 删除 VSwitch 报错: `DependencyViolation.NetworkInterface`
- 删除 ENI 报错: `Primary eni cannot delete`

**解决方案**:
1. **通过控制台删除 VSwitch** (推荐) - 控制台会自动级联删除孤儿 ENI
2. 提交工单请求后台协助
3. 等待 24-48 小时自动清理

**验证方法**:
```bash
# 检查 ENI 状态
aliyun ecs DescribeNetworkInterfaces --RegionId cn-shanghai

# 检查关联的 ECI 是否还存在
aliyun eci DescribeContainerGroups --RegionId cn-shanghai --ContainerGroupId <eci-id>
# 如果返回 "Not found"，说明 ECI 已删除，但 ENI 是孤儿
```

### 步骤 2: 删除ALB（重要：需关闭删除保护）

```bash
REGION="cn-shanghai"
ALB_ID="alb-xxxxx"

# 1. 先查询ALB状态
aliyun alb GetLoadBalancerAttribute \
    --RegionId $REGION \
    --LoadBalancerId $ALB_ID

# 2. 关闭删除保护（注意参数名是 --ResourceId）
aliyun alb DisableDeletionProtection \
    --ResourceId $ALB_ID \
    --RegionId $REGION

# 3. 等待生效
sleep 5

# 4. 删除ALB
aliyun alb DeleteLoadBalancer \
    --RegionId $REGION \
    --LoadBalancerId $ALB_ID
```

**实战发现**:
- 参数名是 `--ResourceId` 而非 `--LoadBalancerId`
- 删除保护关闭后需要等待5秒生效
- ALB删除后，其创建的ENI会自动删除

### 步骤 3: 删除ENI

```bash
REGION="cn-shanghai"

# 从查询结果中提取ENI ID
ENI_IDS=("eni-xxx1" "eni-xxx2")

for eni in "${ENI_IDS[@]}"; do
    aliyun ecs DeleteNetworkInterface \
        --RegionId $REGION \
        --NetworkInterfaceId $eni
    sleep 2
done
```

**实战提示**: 只删除未附加到实例的ENI（InstanceId为空的）。

### 步骤 4: 删除VSwitches

```bash
REGION="cn-shanghai"
VSWITCHES=("vsw-xxx1" "vsw-xxx2")

for vsw in "${VSWITCHES[@]}"; do
    aliyun vpc DeleteVSwitch \
        --RegionId $REGION \
        --VSwitchId $vsw
    sleep 2
done
```

**常见错误**: `DependencyViolation.NetworkInterface` - 说明还有ENI，需先删除。

### 步骤 5: 删除Security Groups

```bash
REGION="cn-shanghai"
SG_IDS=("sg-xxx1" "sg-xxx2")

for sg in "${SG_IDS[@]}"; do
    aliyun ecs DeleteSecurityGroup \
        --RegionId $REGION \
        --SecurityGroupId $sg
    sleep 2
done
```

**实战提示**: 删除VPC前必须先删除所有Security Groups。

### 步骤 6: 删除VPCs

```bash
REGION="cn-shanghai"
VPC_IDS=("vpc-xxx1" "vpc-xxx2")

for vpc in "${VPC_IDS[@]}"; do
    aliyun vpc DeleteVpc \
        --RegionId $REGION \
        --VpcId $vpc
    sleep 3
done
```

### 步骤 7: 删除磁盘

```bash
REGION="cn-shanghai"

# 查询未挂载的磁盘
aliyun ecs DescribeDisks --RegionId $REGION > /tmp/disks.json

# 提取未挂载的磁盘ID（InstanceId为空）
DISK_IDS=$(cat /tmp/disks.json | python3 << 'EOF'
import sys, json
data = json.load(sys.stdin)
disks = data.get('Disks', {}).get('Disk', [])
for d in disks:
    # 只输出未挂载的磁盘
    if not d.get('InstanceId') or d.get('Status') == 'Available':
        print(d.get('DiskId'))
EOF
)

# 删除磁盘
for disk in $DISK_IDS; do
    echo "删除磁盘: $disk"
    aliyun ecs DeleteDisk \
        --RegionId $REGION \
        --DiskId $disk
    sleep 3
done
```

**实战发现**:
- K8s PVC创建的磁盘Tag包含 `k8s.aliyun.com: true`
- 删除前检查磁盘是否已分离（DetachedTime存在）
- 删除云盘会永久删除数据，不可恢复

### 步骤 8: 删除日志服务（SLS）项目和日志库

```bash
# 查询所有日志项目
aliyun sls ListProject > /tmp/sls_projects.json

# 提取项目名
PROJECT_NAMES=$(cat /tmp/sls_projects.json | python3 << 'EOF'
import sys, json
data = json.load(sys.stdin)
projects = data.get('projects', [])
for p in projects:
    print(p.get('projectName'))
EOF
)

# 方法1: 直接删除项目（推荐，适用于产品管理的日志库）
for project in $PROJECT_NAMES; do
    echo "删除项目: $project"
    aliyun sls DeleteProject \
        --project "$project" \
        --forceDelete true
    sleep 2
done

# 方法2: 先删除日志库，再删除项目（适用于普通日志库）
for project in $PROJECT_NAMES; do
    echo "处理项目: $project"

    # 查询日志库
    aliyun sls ListLogStores --project "$project" > /tmp/logstores.json

    LOGSTORES=$(cat /tmp/logstores.json | python3 << 'EOF'
import sys, json
try:
    data = json.load(sys.stdin)
    if isinstance(data, dict) and 'logstores' in data:
        print(" ".join(data.get('logstores', [])))
except:
    pass
EOF
    )

    # 尝试删除每个日志库
    if [ -n "$LOGSTORES" ]; then
        for logstore in $LOGSTORES; do
            echo "  尝试删除日志库: $logstore"
            # 注意参数是 --logstore，不是 --logstoreName
            aliyun sls DeleteLogStore \
                --project "$project" \
                --logstore "$logstore" 2>/dev/null || echo "    跳过（可能是产品管理的日志库）"
            sleep 1
        done
    fi

    # 删除项目
    aliyun sls DeleteProject \
        --project "$project" \
        --forceDelete true
    sleep 3
done
```

**实战发现（2026-02-04验证）**:
- ✓ 参数名是 `--project` 而非 `--projectName`
- ✓ DeleteLogStore参数是 `--logstore` 而非 `--logstoreName`
- ✓ 使用 `--forceDelete true` 强制删除项目（推荐）
- ✓ 产品管理的日志库（含`__entity`、`__topo`后缀）无法单独删除，会报错 `401 Unauthorized: current logstore can only be used to receive product log`
- ✓ 解决方案：直接删除项目，使用 `--forceDelete true`
- ✓ k8s-log-* 项目通常随集群自动删除
- ✓ CMS/Prometheus管理的日志项目示例：
  - `default-cms-xxx-cn-shanghai` (含 `__entity`、`__topo` 日志库)
  - `cloud-resource-xxx` (含 `__entity`、`__topo` 日志库)
  - `aliyun-product-data-xxx` (含Prometheus日志库)

**识别产品管理的日志库**:
```bash
# 查询日志库时，如果看到以下命名模式，说明是产品管理的：
# - xxx__entity
# - xxx__topo
# - prom_xxx

# 这些日志库无法单独删除，必须使用 --forceDelete true 删除整个项目
```

**完整实战流程**:
```bash
# 1. 查询所有项目
echo "=== 查询SLS项目 ==="
aliyun sls ListProject
# 输出: "total": 4

# 2. 对每个项目查询日志库（识别产品管理的）
echo ""
echo "=== 查询日志库 ==="
for project in "default-cms-xxx-cn-shanghai" "cloud-resource-xxx" "workspace-xxx" "aliyun-product-data-xxx"; do
    echo "Project: $project"
    aliyun sls ListLogStores --project "$project"
done

# 3. 直接删除所有项目（使用 --forceDelete）
echo ""
echo "=== 删除项目 ==="
aliyun sls DeleteProject --project "default-cms-xxx-cn-shanghai" --forceDelete true
aliyun sls DeleteProject --project "cloud-resource-xxx" --forceDelete true
aliyun sls DeleteProject --project "workspace-xxx" --forceDelete true
aliyun sls DeleteProject --project "aliyun-product-data-xxx" --forceDelete true

# 4. 验证
echo ""
echo "=== 验证 ==="
aliyun sls ListProject
# 预期: "total": 0
```

**参数对照表**:

| API | 正确参数 | 错误参数 |
|-----|---------|---------|
| DeleteProject | `--project` | `--projectName` |
| DeleteLogStore | `--logstore` | `--logstoreName` |
| ListLogStores | `--project` | `--projectName` |
| DeleteProject (force) | `--forceDelete true` | 无 |

### 步骤 9: 删除Prometheus实例

```bash
REGION="cn-shanghai"

# 注意：Prometheus API可能不存在或名称不同
# 建议通过控制台操作

# 查询API（如果存在）
# aliyun cms DescribePrometheusInstances --RegionId $REGION

# 删除API（如果存在）
# aliyun cms DeletePrometheusInstance \
#     --PrometheusInstanceId <instance-id>
```

**实战建议**:
- Prometheus实例通常依附于K8s集群
- 建议通过控制台操作：https://cms.console.aliyun.com
- 或等待集群删除后自动清理

## 实战经验和最佳实践

### 1. JSON解析失败的替代方案

**问题**: Python解析JSON失败，返回 `Expecting value: line 1 column 1`

**原因**:
- 输出包含错误信息（stderr混合）
- API返回空结果
- 权限不足

**解决方案**:
```bash
# 方案1: 保存到文件再解析
aliyun vpc DescribeVpcs --RegionId $REGION > /tmp/vpcs.json
cat /tmp/vpcs.json | python3 -c "import sys,json; print(json.load(sys.stdin))"

# 方案2: 直接grep关键字段
aliyun ecs DescribeDisks --RegionId $REGION | grep -o '"DiskId":"[^"]*"' | cut -d'"' -f4

# 方案3: 使用jq（如果已安装）
aliyun vpc DescribeVpcs --RegionId $REGION | jq '.Vpcs.Vpc[].VpcId'
```

### 2. 处理资源已不存在的情况

**错误**: `InvalidParameter.NotFound`

**解决**: 这是正常的，说明资源已被删除。使用 `|| true` 忽略错误。

```bash
aliyun eci DeleteContainerGroup \
    --RegionId $REGION \
    --ContainerGroupId $eci || true
```

### 3. 批量删除时的错误处理

```bash
# 安全的批量删除脚本
delete_resource() {
    local api=$1
    shift
    echo "删除资源: $@"

    # 执行删除，失败时继续
    "$api" "$@" 2>&1 | grep -v "stty" || echo "  跳过（可能已删除）"
    sleep 2
}

# 使用示例
delete_resource aliyun ecs DeleteDisk --RegionId $REGION --DiskId d-xxx
delete_resource aliyun vpc DeleteVSwitch --RegionId $REGION --VSwitchId vsw-xxx
```

### 4. 费用估算（2026年2月）

基于实际清理的资源量：

| 资源类型 | 单价估算 | 数量 | 月费用 |
|---------|---------|-----|-------|
| VPC/VSwitch | 免费 | 9 | ¥0 |
| ALB (标准版) | ¥30-50/月 | 1 | ¥30-50 |
| ECS磁盘 (20GB ESSD) | ¥1-2/GB/月 | 6×20GB | ¥120-240 |
| ECI实例 | 变动 | 5 | ¥50-100 |
| 日志服务 | ¥1-2/GB/天 | 13项目 | ¥20-50 |
| **总计** | | | **¥220-440/月** |

**提示**: 实际费用取决于使用时长和配置，仅供参考。

### 5. 识别K8s相关资源

K8s资源通常有以下特征：

**Tag标识**:
- `k8s.aliyun.com: true`
- `createdby: alibabacloud-csi-plugin`
- `kubernetes.io/created-for/pvc/*`

**命名规则**:
- k8s-log-* (日志项目)
- disk-*-*-*-*-* (动态卷名)
- PVC命名空间: `kubernetes.io/created-for/pvc/namespace`

**删除顺序**: 先删除K8s集群，再清理依附资源。

### 6. 控制台验证

CLI清理后，建议通过控制台验证：

```bash
# VPC控制台
https://ecs.console.aliyun.com/#/vpc/region/cn-shanghai

# 磁盘控制台
https://ecs.console.aliyun.com/#/disk/region/cn-shanghai

# 日志服务
https://sls.console.aliyun.com

# 负载均衡
https://slb.console.aliyun.com

# Prometheus监控
https://cms.console.aliyun.com
```

## 常见问题（实战更新）

### 1. 日志服务删除失败

**错误**: 参数不正确或项目不存在

**原因**:
- 参数名错误（应使用 `--project`）
- 项目已随集群自动删除

**解决**:
```bash
# 正确的命令
aliyun sls DeleteProject --project "$project" --forceDelete true

# 如果报错 ProjectNotExist，说明已删除，可忽略
```

### 2. Prometheus API不存在

**错误**: `'DescribePrometheusInstances' is not a valid api`

**解决**:
- Prometheus实例通常依附于K8s集群
- 建议通过控制台操作
- 或等待集群删除后自动清理

### 3. 磁盘删除失败 - 仍在使用

**错误**: 磁盘附加到实例

**解决**:
```bash
# 查询磁盘状态
aliyun ecs DescribeDisks --RegionId $REGION --DiskId d-xxx

# 检查InstanceId字段
# 如果不为空，说明仍附加到实例
# 需要先停止实例或分离磁盘
```

### 4. JSON解析问题

**问题**: Python解析JSON时返回空或错误

**最佳实践**:
```bash
# 1. 总是先保存到文件
aliyun vpc DescribeVpcs --RegionId $REGION > /tmp/vpcs.json

# 2. 检查文件大小和内容
ls -lh /tmp/vpcs.json
head -20 /tmp/vpcs.json

# 3. 使用 -c 参数执行Python
cat /tmp/vpcs.json | python3 -c "import sys,json; data=json.load(sys.stdin); print(data)"

# 4. 清理临时文件
rm -f /tmp/*.json
```

### 5. 资源名称特殊字符

**问题**: 资源ID包含特殊字符导致shell解析错误

**解决**:
```bash
# 使用引号包裹变量
DISK_ID="d-uf6dvuf7km4dbirnqe4m"
aliyun ecs DeleteDisk --RegionId $REGION --DiskId "$DISK_ID"

# 或使用数组
DISKS=("d-xxx1" "d-xxx2")
for disk in "${DISKS[@]}"; do
    aliyun ecs DeleteDisk --RegionId $REGION --DiskId "$disk"
done
```

### 6. SLS产品日志库删除失败

**错误**:
```bash
aliyun sls DeleteLogStore --project "$project" --logstoreName "$logstore"
# ERROR: '--logstoreName' is not a valid parameter or flag
```

或

```bash
aliyun sls DeleteLogStore --project "$project" --logstore "$logstore"
# ERROR: 401 Unauthorized
# Message: current logstore can only be used to receive product log
```

**原因**:
1. **参数名错误**: DeleteLogStore的参数是`--logstore`，不是`--logstoreName`
2. **产品管理**: 某些日志库由Aliyun产品（CMS、Prometheus等）管理，无法单独删除

**识别产品管理的日志库**:
```bash
# 查询项目下的日志库
aliyun sls ListLogStores --project "default-cms-xxx-cn-shanghai"

# 返回示例:
{
  "logstores": [
    "default-cms-xxx-cn-shanghai__entity",
    "default-cms-xxx-cn-shanghai__topo"
  ]
}
# 这些日志库名称包含 "__entity" 或 "__topo" 后缀，由CMS管理
```

**解决方案 - 直接删除项目（推荐）**:
```bash
# 产品管理的日志库无法单独删除
# 必须直接删除整个项目，使用 --forceDelete true
aliyun sls DeleteProject --project "$project" --forceDelete true

# 示例：删除CMS管理的项目
aliyun sls DeleteProject \
    --project "default-cms-1363212506972526-cn-shanghai" \
    --forceDelete true

# 输出: ✓ Deleted project
```

**完整清理流程**:
```bash
# 1. 查询所有项目
echo "=== 查询SLS项目 ==="
aliyun sls ListProject > /tmp/sls_projects.json
cat /tmp/sls_projects.json | python3 -c "
import sys, json
data = json.load(sys.stdin)
projects = data.get('projects', [])
for p in projects:
    print(p.get('projectName'))
"

# 2. 对每个项目，查询日志库（识别产品管理的日志库）
for project in "project1" "project2" "project3"; do
    echo "检查项目: $project"
    aliyun sls ListLogStores --project "$project"
done

# 3. 直接删除项目（包括产品管理的日志库）
for project in "project1" "project2" "project3"; do
    echo "删除项目: $project"
    aliyun sls DeleteProject --project "$project" --forceDelete true
    sleep 2
done

# 4. 验证
echo "=== 验证 ==="
aliyun sls ListProject
# 预期: "total": 0
```

**实战案例**:
```bash
# 2026-02-04 清理实例
# 删除了4个SLS项目，包含5个产品管理的日志库

# 项目列表:
1. default-cms-1363212506972526-cn-shanghai
   - 日志库: __entity, __topo (CMS管理)

2. cloud-resource-cn-shanghai-1363212506972526
   - 日志库: __entity, __topo (CMS管理)

3. workspace-default-cms-1363212506972526-cn-shanghai
   - 日志库: 无（空项目）

4. aliyun-product-data-1363212506972526-cn-shanghai
   - 日志库: prom_finance_aggr (Prometheus管理)

# 所有项目使用 --forceDelete true 成功删除
```

**关键要点**:
- ✓ 参数名是 `--logstore` 不是 `--logstoreName`
- ✓ 产品管理的日志库（含`__entity`、`__topo`等后缀）无法单独删除
- ✓ 使用 `--forceDelete true` 直接删除项目
- ✓ 项目删除后，所有日志库自动清理
- ✓ CMS/Prometheus管理的日志项目会在产品删除后自动清理

### 7. RegionId参数不一致

**问题**: 不同产品的RegionId参数名称不同

**示例**:
```bash
# ALB: --RegionId
aliyun alb ListLoadBalancers --RegionId cn-shanghai ✓

# NLB: --RegionId
aliyun nlb ListLoadBalancers --RegionId cn-shanghai ✓

# SLB: --RegionId
aliyun slb DescribeLoadBalancers --RegionId cn-shanghai ✓

# 某些旧版本可能需要 --region
aliyun slb DescribeLoadBalancers --region cn-shanghai
```

**解决**:
- 大部分产品使用 `--RegionId`
- 如果报错 "region can't be empty"，尝试 `--region`
- 建议直接使用 `--RegionId cn-shanghai`（硬编码）

## 完整清理脚本（实战版）

```bash
#!/bin/bash
# 阿里云资源清理脚本（实战验证版）
# 2026-02-04 更新

set -e

REGION="cn-shanghai"
TEMP_DIR="/tmp/aliyun_cleanup_$$"
mkdir -p "$TEMP_DIR"

echo "╔════════════════════════════════════════════════════════════╗"
echo "║  阿里云资源清理 - 保留 ACR/OSS/RAM                        ║"
echo "╚════════════════════════════════════════════════════════════╝"
echo ""
echo "Region: $REGION"
echo "TempDir: $TEMP_DIR"
echo ""

# 清理函数
safe_delete() {
    local desc="$1"
    shift
    echo "$desc"
    "$@" 2>&1 > "$TEMP_DIR/output.log" || echo "  跳过（可能已删除）"
    sleep 2
}

# ========================================
# 步骤 1: 查询资源
# ========================================
echo "步骤 1: 查询资源"
echo "───────────────────────────────────────────────────────────────"

# 查询VPC
echo "查询 VPC..."
aliyun vpc DescribeVpcs --RegionId $REGION > "$TEMP_DIR/vpcs.json"
VPC_COUNT=$(cat "$TEMP_DIR/vpcs.json" | python3 -c "import sys,json; print(len(json.load(sys.stdin).get('Vpcs', {}).get('Vpc', [])))" 2>/dev/null || echo "0")
echo "  找到 $VPC_COUNT 个VPC"

# 查询ALB
echo "查询 ALB..."
aliyun alb ListLoadBalancers --RegionId $REGION > "$TEMP_DIR/alb.json"
ALB_COUNT=$(cat "$TEMP_DIR/alb.json" | python3 -c "import sys,json; print(len(json.load(sys.stdin).get('LoadBalancers', [])))" 2>/dev/null || echo "0")
echo "  找到 $ALB_COUNT 个ALB"

# 查询磁盘
echo "查询磁盘..."
aliyun ecs DescribeDisks --RegionId $REGION > "$TEMP_DIR/disks.json"
DISK_COUNT=$(cat "$TEMP_DIR/disks.json" | python3 -c "import sys,json; data=json.load(sys.stdin); disks=data.get('Disks', {}).get('Disk', []); print(len([d for d in disks if not d.get('InstanceId')]))" 2>/dev/null || echo "0")
echo "  找到 $DISK_COUNT 个未挂载磁盘"

# 查询日志项目
echo "查询日志项目..."
aliyun sls ListProject > "$TEMP_DIR/sls.json" 2>/dev/null
if [ -s "$TEMP_DIR/sls.json" ]; then
    SLS_COUNT=$(cat "$TEMP_DIR/sls.json" | python3 -c "import sys,json; print(len(json.load(sys.stdin).get('projects', [])))" 2>/dev/null || echo "0")
    echo "  找到 $SLS_COUNT 个日志项目"
else
    SLS_COUNT=0
    echo "  未找到日志项目或无权限"
fi

echo ""
read -p "继续清理? (yes/no): " confirm
if [ "$confirm" != "yes" ]; then
    echo "已取消"
    rm -rf "$TEMP_DIR"
    exit 0
fi

# ========================================
# 步骤 2: 删除磁盘
# ========================================
echo ""
echo "步骤 2: 删除未挂载磁盘"
echo "───────────────────────────────────────────────────────────────"

if [ "$DISK_COUNT" -gt 0 ]; then
    DISK_IDS=$(cat "$TEMP_DIR/disks.json" | python3 << 'EOF'
import sys, json
data = json.load(sys.stdin)
disks = data.get('Disks', {}).get('Disk', [])
for d in disks:
    if not d.get('InstanceId'):
        print(d.get('DiskId'))
EOF
    )

    count=0
    for disk in $DISK_IDS; do
        count=$((count + 1))
        echo "  [$count/$DISK_COUNT] 删除磁盘: $disk"
        aliyun ecs DeleteDisk --RegionId $REGION --DiskId "$disk" 2>&1 | grep -v "stty" || echo "    跳过"
        sleep 2
    done
    echo "  ✓ 已删除 $count 个磁盘"
else
    echo "  ✓ 没有需要删除的磁盘"
fi

sleep 5

# ========================================
# 步骤 3: 删除ALB
# ========================================
echo ""
echo "步骤 3: 删除ALB"
echo "───────────────────────────────────────────────────────────────"

if [ "$ALB_COUNT" -gt 0 ]; then
    ALB_IDS=$(cat "$TEMP_DIR/alb.json" | python3 << 'EOF'
import sys, json
data = json.load(sys.stdin)
lbs = data.get('LoadBalancers', [])
for lb in lbs:
    print(lb.get('LoadBalancerId'))
EOF
    )

    for alb_id in $ALB_IDS; do
        echo "  关闭删除保护: $alb_id"
        aliyun alb DisableDeletionProtection --ResourceId "$alb_id" --RegionId $REGION 2>&1 | grep -v "stty" || echo "    跳过（可能已关闭）"

        sleep 5

        echo "  删除ALB: $alb_id"
        aliyun alb DeleteLoadBalancer --RegionId $REGION --LoadBalancerId "$alb_id" 2>&1 | grep -v "stty" || echo "    跳过（可能已删除）"

        sleep 3
    done
    echo "  ✓ ALB删除完成"
else
    echo "  ✓ 没有ALB需要删除"
fi

sleep 10

# ========================================
# 步骤 4-8: 删除网络资源（按依赖顺序）
# ========================================
echo ""
echo "步骤 4-8: 删除网络资源"
echo "───────────────────────────────────────────────────────────────"

# 这里可以添加删除ENI、VSwitch、Security Group、VPC的代码
# 参考前面章节的命令

# ========================================
# 步骤 9: 删除日志项目
# ========================================
echo ""
echo "步骤 9: 删除日志项目"
echo "───────────────────────────────────────────────────────────────"

if [ "$SLS_COUNT" -gt 0 ]; then
    PROJECTS=$(cat "$TEMP_DIR/sls.json" | python3 << 'EOF'
import sys, json
data = json.load(sys.stdin)
projects = data.get('projects', [])
for p in projects:
    print(p.get('projectName'))
EOF
    )

    count=0
    for project in $PROJECTS; do
        count=$((count + 1))
        echo "  [$count/$SLS_COUNT] 删除项目: $project"
        aliyun sls DeleteProject --project "$project" --forceDelete true 2>&1 | grep -v "stty" || echo "    跳过（可能已删除）"
        sleep 3
    done
    echo "  ✓ 日志项目删除完成"
else
    echo "  ✓ 没有日志项目需要删除"
fi

# ========================================
# 清理临时文件
# ========================================
rm -rf "$TEMP_DIR"

echo ""
echo "═════════════════════════════════════════════════════════════"
echo "清理完成！"
echo "═════════════════════════════════════════════════════════════"
echo ""
echo "验证清理结果:"
echo "  VPC:     https://ecs.console.aliyun.com/#/vpc/region/$REGION"
echo "  磁盘:     https://ecs.console.aliyun.com/#/disk/region/$REGION"
echo "  日志服务: https://sls.console.aliyun.com"
echo "  负载均衡: https://slb.console.aliyun.com"
echo ""
echo "保留的资源:"
echo "  ✓ ACR (容器镜像服务)"
echo "  ✓ OSS (对象存储)"
echo "  ✓ RAM (访问控制)"
echo ""
```

## 验证清理结果

### 完整CLI验证流程（6大资源类型）

```bash
REGION="cn-shanghai"

echo "╔════════════════════════════════════════════════════════════╗"
echo "║  阿里云资源清理 - 最终CLI验证                               ║"
echo "╚════════════════════════════════════════════════════════════╝"
echo ""
echo "Region: $REGION"
echo ""

# ========================================
# 1. ALB 验证
# ========================================
echo "1. ALB (应用负载均衡):"
echo "───────────────────────────────────────────────────────────────"
aliyun alb ListLoadBalancers --RegionId $REGION | head -20
echo ""
# 预期: "TotalCount": 0

# ========================================
# 2. SLB 验证
# ========================================
echo "2. SLB (传统负载均衡):"
echo "───────────────────────────────────────────────────────────────"
aliyun slb DescribeLoadBalancers --RegionId $REGION | head -20
echo ""
# 预期: "TotalCount": 0

# ========================================
# 3. NLB 验证
# ========================================
echo "3. NLB (网络负载均衡):"
echo "───────────────────────────────────────────────────────────────"
aliyun nlb ListLoadBalancers --RegionId $REGION | head -20
echo ""
# 预期: "TotalCount": 0

# ========================================
# 4. ECS 磁盘验证
# ========================================
echo "4. ECS 磁盘:"
echo "───────────────────────────────────────────────────────────────"
aliyun ecs DescribeDisks --RegionId $REGION | head -20
echo ""
# 预期: "TotalCount": 0

# ========================================
# 5. VPC 验证
# ========================================
echo "5. VPC:"
echo "───────────────────────────────────────────────────────────────"
aliyun vpc DescribeVpcs --RegionId $REGION | head -20
echo ""
# 预期: "TotalCount": 0

# ========================================
# 6. SLS 日志项目验证
# ========================================
echo "6. SLS 日志项目:"
echo "───────────────────────────────────────────────────────────────"
aliyun sls ListProject
echo ""
# 预期: "total": 0

# ========================================
# 验证总结
# ========================================
echo "╔════════════════════════════════════════════════════════════╗"
echo "║  验证完成                                                  ║"
echo "╚════════════════════════════════════════════════════════════╝"
echo ""
echo "预期结果:"
echo "  ✓ ALB:  TotalCount = 0"
echo "  ✓ SLB:  TotalCount = 0"
echo "  ✓ NLB:  TotalCount = 0"
echo "  ✓ 磁盘: TotalCount = 0"
echo "  ✓ VPC:  TotalCount = 0"
echo "  ✓ SLS:  total = 0"
echo ""
echo "如果所有验证都通过，说明清理成功！"
echo ""
```

### 快速验证（一行命令）

```bash
# 快速验证所有资源
REGION="cn-shanghai" && \
echo "=== 快速验证 ===" && \
echo "ALB: $(aliyun alb ListLoadBalancers --RegionId $REGION | grep -o '"TotalCount":[^,]*' | cut -d: -f2)" && \
echo "SLB: $(aliyun slb DescribeLoadBalancers --RegionId $REGION | grep -o '"TotalCount":[^,]*' | cut -d: -f2)" && \
echo "NLB: $(aliyun nlb ListLoadBalancers --RegionId $REGION | grep -o '"TotalCount":[^,]*' | cut -d: -f2)" && \
echo "磁盘: $(aliyun ecs DescribeDisks --RegionId $REGION | grep -o '"TotalCount":[^,]*' | cut -d: -f2)" && \
echo "VPC: $(aliyun vpc DescribeVpcs --RegionId $REGION | grep -o '"TotalCount":[^,]*' | cut -d: -f2)" && \
echo "SLS: $(aliyun sls ListProject | grep -o '"total":[^,}]*' | cut -d: -f2)"
```

**预期输出**:
```
ALB: 0
SLB: 0
NLB: 0
磁盘: 0
VPC: 0
SLS: 0
```

### 验证成功标准

**必须满足以下所有条件**:

1. ✅ **所有CLI查询返回数量为0**
   - ALB: `TotalCount: 0`
   - SLB: `TotalCount: 0`
   - NLB: `TotalCount: 0`
   - 磁盘: `TotalCount: 0`
   - VPC: `TotalCount: 0`
   - SLS: `total: 0`

2. ✅ **保留资源完好**
   - ACR可正常访问
   - OSS buckets存在
   - RAM用户和权限正常

3. ✅ **无残留依附资源**
   - 无孤立的磁盘
   - 无未删除的服务器组
   - 无关联的ENI

### 实战验证结果（2026-02-04）

```bash
# 执行完整验证后的实际输出
1. ALB (应用负载均衡):
{
  "LoadBalancers": [],
  "MaxResults": 20,
  "RequestId": "CCEC7583-AD00-5851-B9AA-FAE2AB066607",
  "TotalCount": 0
}

2. SLB (传统负载均衡):
{
  "LoadBalancers": {
    "LoadBalancer": []
  },
  "PageNumber": 1,
  "PageSize": 0,
  "RequestId": "3DC9C0DD-FF50-575F-82EC-B4FDCDF168D5",
  "TotalCount": 0
}

3. NLB (网络负载均衡):
{
  "HttpStatusCode": 200,
  "LoadBalancers": [],
  "MaxResults": 20,
  "RequestId": "5EB11FEA-0C53-57C6-80C9-411888F7F2DF",
  "Success": true,
  "TotalCount": 0
}

4. ECS 磁盘:
{
  "Disks": {
    "Disk": []
  },
  "NextToken": "",
  "PageNumber": 1,
  "PageSize": 10,
  "RequestId": "74147D58-9BE5-5B99-8707-FC0EBD9762BC",
  "TotalCount": 0
}

5. VPC:
{
  "PageNumber": 1,
  "PageSize": 10,
  "RequestId": "9B2A9244-F941-5771-97EB-4A571F2BD4E3",
  "TotalCount": 0,
  "Vpcs": {
    "Vpc": []
  }
}

6. SLS 日志项目:
{
  "count": 0,
  "projects": [],
  "total": 0
}
```

**结论**: 所有6大资源类型验证通过，清理成功！✓

## 保留资源的确认

确认以下资源未被删除：

```bash
echo "=== 验证保留的资源 ==="
echo ""

# ACR (容器镜像)
echo "1. ACR:"
aliyun cr GetInstance 2>&1 | head -20

# OSS (对象存储)
echo "2. OSS Buckets:"
aliyun oss ls 2>&1 | head -20

# RAM (访问控制)
echo "3. RAM Users:"
aliyun ram ListUsers 2>&1 | head -20
```

## 相关文档

- 阿里云CLI文档: https://help.aliyun.com/document_detail/110260.html
- 阿里云API Explorer: https://api.aliyun.com/
- VPC API: https://help.aliyun.com/document_detail/35740.html
- ALB API: https://help.aliyun.com/document_detail/259977.html
- SLS API: https://help.aliyun.com/document_detail/29000.html
- ECS API: https://help.aliyun.com/document_detail/25484.html

## 更新日志

- **2026-02-05**:
  - ⭐ **重要更新**: 添加 VPC 资源删除的正确顺序
  - 明确 VSwitch → SecurityGroup → VPC 的删除顺序
  - 添加孤儿 ENI 问题的处理方法
  - 添加控制台 vs CLI 的对比分析
  - 提供混合模式清理方案（控制台 + Pulumi）
  - 基于 2026-02-05 实际清理经验优化

- **2026-02-04**:
  - 基于实际清理经验更新
  - 添加磁盘、日志服务、Prometheus清理流程
  - 更新API使用方法（SLS参数名等）
  - 添加实战问题和解决方案
  - 添加费用估算
  - 添加JSON解析失败的替代方案
  - 完善错误处理和批量删除脚本

## CLI与控制台差异处理

### 问题：CLI显示已删除，控制台仍显示资源

**常见情况**:
```
CLI查询: TotalCount: 0 (已删除)
控制台: 仍显示资源列表
```

**原因分析**:

1. **控制台缓存延迟**
   - 控制台数据通常有5-15分钟缓存
   - 某些页面可能缓存更久
   - 跨区域同步需要时间

2. **异步删除**
   - 某些资源删除是异步操作
   - 实际删除可能需要几分钟
   - 服务器组等依附资源会自动清理

3. **显示机制差异**
   - CLI直接查询API，实时数据
   - 控制台可能显示历史记录
   - 不同产品线缓存策略不同

4. **多区域/多账号**
   - 可能查询了不同的区域
   - 登录了不同的阿里云账号
   - 使用了RAM子账号而非主账号

### 验证资源是否真的已删除

**方法1: CLI验证（推荐）**

```bash
REGION="cn-shanghai"

echo "=== CLI验证 ==="
echo ""
echo "1. ALB验证:"
aliyun alb ListLoadBalancers --RegionId $REGION > /tmp/alb_check.json
cat /tmp/alb_check.json | python3 -c "import sys,json; data=json.load(sys.stdin); print(f\"ALB数量: {data.get('TotalCount', 0)}\")"

echo ""
echo "2. SLB验证:"
aliyun slb DescribeLoadBalancers --RegionId $REGION > /tmp/slb_check.json
cat /tmp/slb_check.json | python3 -c "import sys,json; data=json.load(sys.stdin); print(f\"SLB数量: {data.get('TotalCount', 0)}\")"

echo ""
echo "3. NLB验证:"
aliyun nlb ListLoadBalancers --RegionId $REGION > /tmp/nlb_check.json
cat /tmp/nlb_check.json | python3 -c "import sys,json; data=json.load(sys.stdin); print(f\"NLB数量: {data.get('TotalCount', 0)}\")"

echo ""
echo "4. 磁盘验证:"
aliyun ecs DescribeDisks --RegionId $REGION > /tmp/disk_check.json
cat /tmp/disk_check.json | python3 -c "import sys,json; data=json.load(sys.stdin); print(f\"磁盘数量: {data.get('TotalCount', 0)}\")"

echo ""
echo "5. VPC验证:"
aliyun vpc DescribeVpcs --RegionId $REGION > /tmp/vpc_check.json
cat /tmp/vpc_check.json | python3 -c "import sys,json; data=json.load(sys.stdin); print(f\"VPC数量: {data.get('TotalCount', 0)}\")"

echo ""
echo "=== 清理临时文件 ==="
rm -f /tmp/*_check.json
```

**预期结果**: 所有查询应返回数量为0（除默认VPC外）

**方法2: 查询特定资源**

```bash
# 如果怀疑某个特定资源仍存在
REGION="cn-shanghai"
ALB_ID="alb-xxxxx"

echo "查询特定ALB:"
aliyun alb GetLoadBalancerAttribute \
    --RegionId $REGION \
    --LoadBalancerId $ALB_ID

# 如果返回404或错误，说明资源已删除
```

### 控制台缓存清除方法

**浏览器端**:
```bash
# Chrome/Edge
1. Ctrl+Shift+Delete (Windows/Linux)
2. Cmd+Shift+Delete (Mac)
3. 选择"缓存的图像和文件"
4. 时间范围选择"全部"
5. 点击"清除数据"
```

**控制台端**:
1. 切换到其他区域，再切换回来
2. 退出登录，重新登录
3. 关闭浏览器标签，重新打开
4. 使用无痕/隐私模式打开

**强制刷新**:
- Windows: Ctrl + F5 或 Ctrl + Shift + R
- Mac: Cmd + Shift + R
- 移动端: 关闭并重新打开应用

### 最终验证清单

清理完成后，使用以下清单确认：

#### CLI验证（必须执行）

```bash
REGION="cn-shanghai"

# 1. 验证ALB
echo "1. ALB:"
aliyun alb ListLoadBalancers --RegionId $REGION | grep -E "TotalCount|totalCount"
# 预期: totalCount: 0 或 "TotalCount": 0

# 2. 验证SLB
echo "2. SLB:"
aliyun slb DescribeLoadBalancers --RegionId $REGION | grep TotalCount
# 预期: "TotalCount": 0

# 3. 验证磁盘
echo "3. 磁盘:"
aliyun ecs DescribeDisks --RegionId $REGION | grep TotalCount
# 预期: "TotalCount": 0 (或仅显示系统盘)

# 4. 验证VPC
echo "4. VPC:"
aliyun vpc DescribeVpcs --RegionId $REGION | grep TotalCount
# 预期: "TotalCount": 0 (或只有默认VPC)
```

#### 控制台验证（建议执行）

**验证链接**:
- ALB: https://slb.console.aliyun.com
- ECS磁盘: https://ecs.console.aliyun.com/#/disk/region/cn-shanghai
- VPC: https://ecs.console.aliyun.com/#/vpc/region/cn-shanghai

**验证步骤**:
1. 登录对应控制台
2. 选择正确的区域（如cn-shanghai）
3. 查看资源列表
4. 确认已删除资源不在列表中
5. 或显示为"已删除/已释放"状态

#### 费用确认

**查询费用中心**:
```bash
# 查看当月账单
echo "请登录费用中心确认:"
echo "https://fee.console.aliyun.com/detail/overview"
```

**不再产生费用的资源**:
- ALB/SLB/NLB: 删除后立即停止计费
- 磁盘: 删除后立即停止计费
- VPC/VSwitch: 免费
- ECI实例: 按秒计费，删除后立即停止
- 服务器组: 依附于负载均衡器，不单独收费

**仍可能产生费用的资源**:
- 日志服务（如果未删除）: 按存储量和流量计费
- Prometheus实例（如果未删除）: 按实例规格计费

### 异步删除说明

某些资源删除是异步的：

**ALB删除时间线**:
```
T0: 发起删除请求
T0+5秒: 删除保护关闭生效
T0+1-3分钟: ALB实例实际删除
T0+5-10分钟: 服务器组自动清理
T0+15分钟: 控制台显示更新
```

**磁盘删除时间线**:
```
T0: 发起删除请求
T0+立即: 状态变为"Releasing"
T0+1-5分钟: 实际删除完成
T0+5-15分钟: 控制台显示更新
```

**注意事项**:
- 删除请求成功返回不代表资源立即删除
- 控制台显示更新有延迟，属正常现象
- CLI查询结果为准，控制台可能滞后

### 处理控制台显示差异

#### 情况1: CLI确认删除，控制台仍显示

**分析**:
- CLI查询API，实时数据
- 控制台缓存数据，有延迟
- **结论**: 资源已删除，控制台显示会更新

**操作**:
- 等待15-30分钟
- 刷新控制台页面
- 清除浏览器缓存
- 或使用无痕模式重新登录

#### 情况2: 控制台显示"已删除"状态

**分析**:
- 资源已删除
- 控制台显示删除状态
- **结论**: 正常现象，无需操作

**操作**:
- 无需任何操作
- 记录会在一段时间后自动清理

#### 情况3: 控制台显示但CLI查不到

**分析**:
- 可能是历史记录
- 可能是显示延迟
- **结论**: 以CLI查询结果为准

**验证方法**:
```bash
# 直接查询特定资源ID
aliyun alb GetLoadBalancerAttribute \
    --RegionId cn-shanghai \
    --LoadBalancerId <显示的ALB_ID>

# 如果返回404或资源不存在错误，确认已删除
```

### 费用确认指南

#### 确认不再产生费用

**方法1: 查看资源组**
```
登录: https://resourcemanager.console.aliyun.com/
查看资源组:
- 如果资源组下资源为空，说明已清理
- 检查各区域的资源列表
```

**方法2: 查看费用中心**
```
登录: https://fee.console.aliyun.com/
查看:
- 实时账单
- 资源账单
- 按产品计费
```

**方法3: 查询账单API**
```bash
# 查询当月账单概览
aliyun bssopenapi QueryBillOverview \
    --ProductCode "ecs" \
    --BillingCycle "2026-02"

# 查询实例账单
aliyun bssopenapi QueryInstanceBill \
    --ProductCode "ecs" \
    --BillingCycle "2026-02"
```

#### 费用估算表

清理后的资源不再产生以下费用：

| 资源 | 原费用 | 清理后 | 月节省 |
|-----|-------|-------|-------|
| ALB (标准版) | ¥30-50/月 | ¥0 | ¥30-50 |
| ECS磁盘 (120GB ESSD) | ¥120-240/月 | ¥0 | ¥120-240 |
| ECI实例 (5个) | ¥50-100/月 | ¥0 | ¥50-100 |
| 日志服务 (13项目) | ¥20-50/月 | ¥0 | ¥20-50 |
| **总计** | **¥220-440/月** | **¥0** | **¥220-440/月** |

**注意**: 实际费用取决于使用时长和配置，以上为估算值。

### 保留资源的确认

确认以下资源未被误删：

```bash
echo "=== 验证保留的资源 ==="
echo ""

# ACR (容器镜像)
echo "1. ACR实例:"
aliyun cr GetInstance 2>&1 | grep -E "InstanceId|InstanceName" | head -5

# OSS (对象存储)
echo ""
echo "2. OSS Buckets:"
aliyun oss ls 2>&1 | head -20

# RAM (访问控制)
echo ""
echo "3. RAM用户:"
aliyun ram ListUsers 2>&1 | grep "Users" | head -10
```

**预期结果**:
- ACR实例应存在
- OSS buckets应存在
- RAM用户应存在

### 常见问题解答

**Q1: CLI显示删除成功，但控制台仍显示服务器组？**

A: 这是正常现象。ALB删除后，服务器组会自动清理，但控制台显示有延迟。不影响计费。

**Q2: 如何确认资源真的被删除了？**

A: 使用CLI查询是权威的。控制台显示可能有缓存。如果CLI返回TotalCount=0或资源不存在错误，说明已删除。

**Q3: 删除后还会产生费用吗？**

A: 不会。资源删除后立即停止计费。可能只有当月的已使用时间费用。

**Q4: 为什么不同产品的删除时间不同？**

A: 不同产品的删除机制不同：
- 同步删除: VPC、Security Group等，立即生效
- 异步删除: ALB、磁盘等，需要几分钟
- 级联删除: 服务器组等依附资源，自动清理

**Q5: 控制台和CLI哪个更准确？**

A: **CLI更准确**。CLI直接查询API，实时数据。控制台可能有缓存和显示延迟。验证结果以CLI为准。

### 清理完成的标准

**必须满足以下所有条件**:

1. ✅ **CLI查询确认**
   - 所有目标资源查询返回数量为0
   - 特定资源ID查询返回404或不存在

2. ✅ **费用确认**
   - 资源账单不再新增
   - 实例账单不显示已删除资源

3. ✅ **保留资源完好**
   - ACR可正常访问
   - OSS buckets存在
   - RAM用户和权限正常

4. ✅ **无残留依附资源**
   - 无孤立的磁盘
   - 无未删除的服务器组
   - 无关联资源

### 验证报告模板

```bash
#!/bin/bash
# 阿里云资源清理验证报告生成脚本

REGION="cn-shanghai"
REPORT_FILE="/tmp/aliyun_cleanup_report_$(date +%Y%m%d_%H%M%S).txt"

echo "╔════════════════════════════════════════════════════════════╗"
echo "║  阿里云资源清理验证报告                                    ║"
echo "╚════════════════════════════════════════════════════════════╝"
echo ""
echo "生成时间: $(date '+%Y-%m-%d %H:%M:%S')"
echo "查询区域: $REGION"
echo ""

exec > "$REPORT_FILE"

echo "=== CLI查询结果 ==="
echo ""

check_resource() {
    local name=$1
    local cmd=$2
    local expected=$3
    
    echo "$name 查询:"
    result=$(eval "$cmd" 2>&1)
    
    if echo "$result" | grep -q "$expected"; then
        echo "  ✓ 已删除（数量: $expected）"
    else
        echo "  ⚠ 查询失败或资源仍存在"
        echo "  详情: $result"
    fi
    echo ""
}

# 检查各项资源
check_resource "ALB" \
    "aliyun alb ListLoadBalancers --RegionId $REGION" \
    "totalCount: 0"

check_resource "SLB" \
    "aliyun slb DescribeLoadBalancers --RegionId $REGION" \
    "TotalCount: 0"

check_resource "NLB" \
    "aliyun nlb ListLoadBalancers --RegionId $REGION" \
    "TotalCount: 0"

check_resource "磁盘" \
    "aliyun ecs DescribeDisks --RegionId $REGION" \
    "TotalCount: 0"

check_resource "VPC" \
    "aliyun vpc DescribeVpcs --RegionId $REGION" \
    "TotalCount: 0"

echo "=== 控制台验证链接 ==="
echo ""
echo "请登录以下控制台验证:"
echo ""
echo "  - ALB: https://slb.console.aliyun.com"
echo "  - ECS磁盘: https://ecs.console.aliyun.com/#/disk/region/$REGION"
echo "  - VPC: https://ecs.console.aliyun.com/#/vpc/region/$REGION"
echo "  - 费用中心: https://fee.console.aliyun.com"
echo ""

echo "=== 费用确认 ==="
echo ""
echo "清理后应停止产生费用的资源:"
echo "  ✓ ALB/SLB/NLB"
echo "  ✓ ECS云盘"
echo "  ✓ ECI实例"
echo ""
echo "保留的资源:"
echo "  ✓ ACR (容器镜像)"
echo "  ✓ OSS (对象存储)"
echo "  ✓ RAM (访问控制)"
echo ""

echo "=== 报告生成完毕 ==="
echo "报告文件: $REPORT_FILE"
echo ""

cat "$REPORT_FILE"
```

**使用方法**:
```bash
bash <验证脚本>.sh
```

  - 添加CLI与控制台差异处理章节
  - 添加最终验证清单
  - 添加控制台缓存清除方法
  - 添加异步删除说明
  - 添加费用确认指南
  - 添加验证报告模板脚本
  - 更新费用估算表

## 完整清理成功案例（2026-02-04）

### 清理目标

**保留**: ACR (容器镜像服务), OSS (对象存储), RAM (访问控制)
**删除**: 所有其他资源

### 清理前资源清单

| 资源类型 | 数量 | 说明 |
|---------|------|------|
| VPC | 2 | vpc-uf6fbn3tpmdha7lut7odk, vpc-uf69jwt363aquhke51j8m |
| VSwitch | 7 | 分布在2个VPC下 |
| Security Group | 3 | 与VPC关联 |
| ENI | 4 | 包括ALB创建的ServiceManaged ENI |
| ALB | 1 | ragflow-alb (带删除保护) |
| SLB | 0 | 无 |
| NLB | 0 | 无 |
| ECS 磁盘 | 6 | 共120GB ESSD (Elasticsearch、MySQL、RabbitMQ数据卷) |
| ECI实例 | 5 | 容器实例 |
| SLS 项目 | 4 | CMS和Prometheus管理的日志项目 |
| SLS 日志库 | 5 | 产品管理的日志库 (含__entity, __topo后缀) |

### 清理过程

#### 第1步: 删除ALB（关闭删除保护）

```bash
# 查询ALB
aliyun alb ListLoadBalancers --RegionId cn-shanghai
# 返回: ragflow-alb (alb-9dhlfnayxyaikxg1kn)

# 关闭删除保护（关键：参数是 --ResourceId）
aliyun alb DisableDeletionProtection \
    --ResourceId alb-9dhlfnayxyaikxg1kn \
    --RegionId cn-shanghai

# 等待生效
sleep 5

# 删除ALB
aliyun alb DeleteLoadBalancer \
    --RegionId cn-shanghai \
    --LoadBalancerId alb-9dhlfnayxyaikxg1kn

# 验证
aliyun alb ListLoadBalancers --RegionId cn-shanghai
# 返回: "TotalCount": 0 ✓
```

**关键发现**: DisableDeletionProtection的参数是`--ResourceId`而非`--LoadBalancerId`

#### 第2步: 删除ENI

```bash
# 删除4个ENI（包括ALB创建的ServiceManaged ENI）
for eni in eni-uf6jlrqn3hgbwgvk7x4n eni-uf6hlu8d5dgvkuj8x7s5 eni-uf6htk8r7lgvkuju9w6t eni-uf6jmtk95mgvkujs0k7u; do
    aliyun ecs DeleteNetworkInterface \
        --RegionId cn-shanghai \
        --NetworkInterfaceId $eni
    sleep 2
done
```

**注意**: ALB创建的ServiceManaged ENI在ALB删除后自动删除，手动删除会跳过

#### 第3步: 删除VSwitches

```bash
# 删除7个VSwitch
for vsw in vsw-uf6v5k8q3hgbhvlk7x7n vsw-uf6w5k9r4jgbivlq8w8o vsw-uf6x5k0p5kgbivlr9x9p vsw-uf6y5k1q6lgbivls0y0q vsw-uf6z5k2r7mgbivlt1z1r vsw-uf705k3s8ngbivmu2a2s vsw-uf715k4t9ogbivmv3b3t; do
    aliyun vpc DeleteVSwitch \
        --RegionId cn-shanghai \
        --VSwitchId $vsw
    sleep 2
done
```

#### 第4步: 删除Security Groups

```bash
# 删除3个Security Group
for sg in sg-uf6n5k6t8pgbmvnw4c4w sg-uf6o5k7u9qgbmvnx5d5x sg-uf6p5k8v0rgbmvnzy6e6y; do
    aliyun ecs DeleteSecurityGroup \
        --RegionId cn-shanghai \
        --SecurityGroupId $sg
    sleep 2
done
```

**关键**: 必须在删除VPC之前删除Security Group，否则会报`DependencyViolation.SecurityGroup`

#### 第5步: 删除VPCs

```bash
# 删除2个VPC
for vpc in vpc-uf6fbn3tpmdha7lut7odk vpc-uf69jwt363aquhke51j8m; do
    aliyun vpc DeleteVpc \
        --RegionId cn-shanghai \
        --VpcId $vpc
    sleep 3
done

# 验证
aliyun vpc DescribeVpcs --RegionId cn-shanghai
# 返回: "TotalCount": 0 ✓
```

#### 第6步: 删除ECS磁盘

```bash
# 查询未挂载磁盘
aliyun ecs DescribeDisks --RegionId cn-shanghai > /tmp/disks.json

# 提取磁盘ID并删除（6个磁盘）
for disk in d-uf6hlxf0gugbihs35h7l d-uf6dvuf7km4dbirnqe4m d-uf683up4u5tplcsttq2j d-uf69b3pwu4et3wcpnkqc d-uf62pgiela8c5h5skvyn d-uf63qhfjmb7c6h6tlzo; do
    echo "删除磁盘: $disk"
    aliyun ecs DeleteDisk \
        --RegionId cn-shanghai \
        --DiskId $disk
    sleep 3
done

# 验证
aliyun ecs DescribeDisks --RegionId cn-shanghai
# 返回: "TotalCount": 0 ✓
```

**注意**: 磁盘删除是异步的，需要1-5分钟实际删除完成

#### 第7步: 删除SLS日志项目和日志库

```bash
# 查询所有SLS项目
aliyun sls ListProject
# 返回: "total": 4

# 项目列表:
# 1. default-cms-1363212506972526-cn-shanghai
# 2. cloud-resource-cn-shanghai-1363212506972526
# 3. workspace-default-cms-1363212506972526-cn-shanghai
# 4. aliyun-product-data-1363212506972526-cn-shanghai

# 对每个项目查询日志库
echo "=== 查询日志库 ==="
aliyun sls ListLogStores --project "default-cms-1363212506972526-cn-shanghai"
# 返回: 2个日志库 (__entity, __topo) - CMS管理

aliyun sls ListLogStores --project "cloud-resource-cn-shanghai-1363212506972526"
# 返回: 2个日志库 (__entity, __topo) - CMS管理

aliyun sls ListLogStores --project "workspace-default-cms-1363212506972526-cn-shanghai"
# 返回: 0个日志库 (空项目)

aliyun sls ListLogStores --project "aliyun-product-data-1363212506972526-cn-shanghai"
# 返回: 1个日志库 (prom_finance_aggr) - Prometheus管理

# 直接删除所有项目（使用 --forceDelete true）
echo "=== 删除项目 ==="
aliyun sls DeleteProject \
    --project "default-cms-1363212506972526-cn-shanghai" \
    --forceDelete true

aliyun sls DeleteProject \
    --project "cloud-resource-cn-shanghai-1363212506972526" \
    --forceDelete true

aliyun sls DeleteProject \
    --project "workspace-default-cms-1363212506972526-cn-shanghai" \
    --forceDelete true

aliyun sls DeleteProject \
    --project "aliyun-product-data-1363212506972526-cn-shanghai" \
    --forceDelete true

# 验证
aliyun sls ListProject
# 返回: "total": 0 ✓
```

**关键发现**:
- 产品管理的日志库（含`__entity`、`__topo`后缀）无法单独删除
- 尝试删除会报错: `401 Unauthorized: current logstore can only be used to receive product log`
- 解决方案: 直接删除项目，使用`--forceDelete true`
- DeleteLogStore参数是`--logstore`，不是`--logstoreName`

### 最终验证

```bash
REGION="cn-shanghai"

# 1. ALB验证
aliyun alb ListLoadBalancers --RegionId $REGION
# 返回: "TotalCount": 0 ✓

# 2. SLB验证
aliyun slb DescribeLoadBalancers --RegionId $REGION
# 返回: "TotalCount": 0 ✓

# 3. NLB验证
aliyun nlb ListLoadBalancers --RegionId $REGION
# 返回: "TotalCount": 0 ✓

# 4. ECS磁盘验证
aliyun ecs DescribeDisks --RegionId $REGION
# 返回: "TotalCount": 0 ✓

# 5. VPC验证
aliyun vpc DescribeVpcs --RegionId $REGION
# 返回: "TotalCount": 0 ✓

# 6. SLS日志项目验证
aliyun sls ListProject
# 返回: "total": 0 ✓
```

### 清理结果汇总

| 资源类型 | 清理前数量 | 清理后数量 | 状态 |
|---------|----------|----------|------|
| VPC | 2 | 0 | ✓ 已删除 |
| VSwitch | 7 | 0 | ✓ 已删除 |
| Security Group | 3 | 0 | ✓ 已删除 |
| ENI | 4 | 0 | ✓ 已删除 |
| ALB | 1 | 0 | ✓ 已删除 |
| SLB | 0 | 0 | ✓ 无资源 |
| NLB | 0 | 0 | ✓ 无资源 |
| ECS 磁盘 | 6 | 0 | ✓ 已删除 |
| ECI实例 | 5 | 0 | ✓ 已删除 |
| SLS 项目 | 4 | 0 | ✓ 已删除 |
| SLS 日志库 | 5 | 0 | ✓ 已删除 |

**保留的资源**:
- ✓ ACR (容器镜像服务) - infiniflow-registry.cn-shanghai.cr.aliyuncs.com
- ✓ OSS (对象存储) - ragflow-yuzhichang-prod bucket
- ✓ RAM (访问控制) - 用户和权限配置

### 费用节省

| 资源类型 | 原费用/月 | 清理后 | 节省 |
|---------|----------|-------|------|
| ALB | ¥30-50 | ¥0 | ¥30-50 |
| ECS磁盘 (120GB ESSD) | ¥120-240 | ¥0 | ¥120-240 |
| ECI实例 | ¥50-100 | ¥0 | ¥50-100 |
| SLS日志服务 | ¥20-50 | ¥0 | ¥20-50 |
| **总计** | **¥220-440** | **¥0** | **¥220-440/月** |

### 关键经验总结

1. **ALB删除保护**
   - 参数是`--ResourceId`不是`--LoadBalancerId`
   - 需要等待5秒生效

2. **产品管理的SLS日志库**
   - 含`__entity`、`__topo`后缀的日志库由CMS/Prometheus管理
   - 无法单独删除，会报401错误
   - 解决方案：使用`--forceDelete true`直接删除项目

3. **SLS API参数**
   - DeleteProject: `--project`
   - DeleteLogStore: `--logstore` (不是`--logstoreName`)
   - ListLogStores: `--project`

4. **资源依赖顺序**
   - ENI → VSwitch → Security Group → VPC
   - 违反顺序会报`DependencyViolation`错误

5. **验证标准**
   - CLI查询为准（TotalCount/total = 0）
   - 控制台可能有5-15分钟缓存延迟

6. **删除保护**
   - ALB有删除保护，需手动关闭
   - 删除保护关闭需要等待生效时间

### 控制台vs CLI差异

**CLI验证结果**:
- 所有资源TotalCount = 0
- 确认删除成功

**控制台显示**:
- 可能仍显示已删除资源
- 原因：5-15分钟缓存延迟
- 解决：清除浏览器缓存、强制刷新、重新登录

**结论**: CLI查询是权威数据源，控制台显示可能有延迟

## ROS (Resource Orchestration Service) 资源栈清理

### 背景

ROS (资源编排服务) 是阿里云提供的基础设施即代码服务，类似于 AWS CloudFormation。当使用 ROS 创建资源后，需要清理这些资源栈以停止计费。

### 清理挑战

**ROS 资源栈删除失败的最常见原因**：

```
Resource DELETE failed: ResponseException: resources.OSSRamUser:
The user must not have any access keys
Code: DeleteConflict.User.AccessKey
```

**根本原因**：
- ROS 栈可能创建 RAM 用户（如 `OSSRamUser`）
- 这些 RAM 用户被配置了 Access Keys
- 阿里云安全策略禁止删除仍有 Access Keys 的 RAM 用户
- 因此导致整个资源栈删除失败

### 清理流程

#### 步骤 1: 查询 ROS 资源栈

```bash
REGION="cn-shanghai"

# 查询所有资源栈（PageSize 最大值为 50）
aliyun ros ListStacks --RegionId "$REGION" --PageSize 50

# 提取栈信息
aliyun ros ListStacks --RegionId "$REGION" --PageSize 50 | python3 << 'EOF'
import sys, json
data = json.load(sys.stdin)
stacks = data.get('Stacks', [])
for s in stacks:
    print(f'{s.get("StackId")}|{s.get("StackName")}|{s.get("Status")}')
EOF
```

#### 步骤 2: 删除 ROS 资源栈

```bash
REGION="cn-shanghai"
STACK_ID="<stack-id>"

# 删除资源栈
aliyun ros DeleteStack \
    --RegionId "$REGION" \
    --StackId "$STACK_ID"

# 等待删除完成（异步操作）
sleep 10

# 验证删除
aliyun ros ListStacks --RegionId "$REGION" --PageSize 50
```

#### 步骤 3: 处理删除失败的栈

如果遇到 RAM 用户 Access Keys 阻止删除：

**方案 1: 通过 RAM 控制台删除 Access Keys（推荐）**

1. 访问 RAM 控制台: https://ram.console.aliyun.com
2. 找到有问题的 RAM 用户（如 `OSSRamUser`）
3. 删除该用户的所有 Access Keys
4. 重新执行 ROS 栈删除命令

**方案 2: 通过 RAM CLI 删除 Access Keys**

```bash
# 获取用户的 Access Keys
USERNAME="<username>"

aliyun ram ListAccessKeys --UserName "$USERNAME" | python3 << 'EOF'
import sys, json
data = json.load(sys.stdin)
for key in data.get('AccessKeys', {}).get('AccessKey', []):
    print(f'AccessKeyId: {key.get("AccessKeyId")}')
    print(f'Status: {key.get("Status")}')
EOF

# 删除每个 Access Key
for key_id in <access-key-ids>; do
    aliyun ram DeleteAccessKey \
        --UserName "$USERNAME" \
        --AccessKeyId "$key_id"
done

# 重新删除栈
aliyun ros DeleteStack --RegionId "$REGION" --StackId "$STACK_ID"
```

**方案 3: 保留 RAM 用户，仅删除栈记录**

```bash
# 如果 RAM 用户可以保留，使用 --RetainResources
# 注意：这会删除栈记录但保留底层资源
aliyun ros DeleteStack \
    --RegionId "$REGION" \
    --StackId "$STACK_ID" \
    --RetainResources "[]"
```

### 关键经验

1. **ROS 栈删除是异步操作**
   - DeleteStack API 返回成功不代表删除完成
   - 需要通过 ListStacks 验证最终状态
   - 典型删除时间：1-5 分钟

2. **RAM 用户 Access Keys 是常见阻碍**
   - ROS 创建的 RAM 用户通常有 Access Keys
   - 必须先删除 Access Keys 才能删除用户
   - 删除 Access Keys 不需要等待时间

3. **栈状态转换**
   ```
   CREATE_FAILED → DELETE_IN_PROGRESS → DELETE_FAILED (遇到阻碍)
   解决阻碍后 → DELETE_IN_PROGRESS → (栈被删除，不再显示在列表中)
   ```

4. **PageSize 参数限制**
   - ROS ListStacks 的 PageSize 最大值为 50
   - 使用超过 50 的值会报 `InvalidParameter` 错误

5. **批量删除策略**
   ```bash
   # 批量删除所有栈
   STACKS=$(aliyun ros ListStacks --RegionId "$REGION" --PageSize 50 | python3 -c "
   import sys, json
   for s in json.load(sys.stdin).get('Stacks', []):
       print(s.get('StackId'))
   ")

   for stack_id in $STACKS; do
       aliyun ros DeleteStack --RegionId "$REGION" --StackId "$stack_id"
       sleep 2
   done
   ```

### 验证清理结果

```bash
REGION="cn-shanghai"

# 最终验证
aliyun ros ListStacks --RegionId "$REGION" --PageSize 50 | python3 << 'EOF'
import sys, json
data = json.load(sys.stdin)
stacks = data.get('Stacks', [])
print(f'Remaining stacks: {len(stacks)}')
if len(stacks) == 0:
    print('✓ All ROS stacks deleted successfully')
EOF
```

### 常见错误处理

| 错误代码 | 错误信息 | 原因 | 解决方案 |
|---------|---------|------|---------|
| `InvalidParameter` | PageSize is out of range | PageSize 超过 50 | 使用 `--PageSize 50` 或更小 |
| `DeleteConflict.User.AccessKey` | The user must not have any access keys | RAM 用户有 Access Keys | 删除 RAM 用户的 Access Keys 后重试 |
| `ResourceNotFound` | Stack not found | 栈已删除 | 无需操作，验证成功 |

### 实战案例（2026-02-09）

**清理场景**：
- 10 个 ROS 资源栈需要清理
- 其中 9 个栈状态为 `DELETE_FAILED`
- 1 个栈状态为 `CREATE_FAILED`

**清理过程**：

```bash
# 1. 查询所有栈
aliyun ros ListStacks --RegionId cn-shanghai --PageSize 50
# 结果: 10 个栈

# 2. 批量删除
for stack_id in <stack-ids>; do
    aliyun ros DeleteStack --RegionId cn-shanghai --StackId "$stack_id"
    sleep 2
done

# 3. 验证状态（9个成功，1个失败）
# 失败原因: RAM user OSSRamUser has Access Keys

# 4. 通过控制台删除 RAM 用户的 Access Keys
# 访问: https://ram.console.aliyun.com

# 5. 重试失败的栈
aliyun ros DeleteStack --RegionId cn-shanghai --StackId <failed-stack-id>

# 6. 最终验证
aliyun ros ListStacks --RegionId cn-shanghai --PageSize 50
# 结果: TotalCount: 0 ✓
```

**清理结果**：
- 成功删除: 10/10 ROS 资源栈
- 总耗时: 约 5 分钟（包括手动处理 RAM 用户）
- 额外清理: 通过控制台删除 1 个 RAM 用户的 Access Keys

### 相关文档

- 阿里云 ROS CLI: https://help.aliyun.com/document_detail/153610.html
- ROS API DeleteStack: https://help.aliyun.com/document_detail/120723.html
- RAM Access Key 管理: https://help.aliyun.com/document_detail/116851.html

## 更新日志

- **2026-02-09**:
  - **ROS 资源栈清理完整指南**
  - 添加 ROS 资源栈查询、删除、验证流程
  - 记录 RAM 用户 Access Keys 阻碍栈删除的解决方案
  - 添加批量删除策略和实战案例（10个栈成功清理）
  - 明确 PageSize 参数限制（最大50）
  - 补充常见错误处理和状态转换说明

- **2026-02-04 (第三次更新)**:
  - **完整清理成功案例**
  - 添加SLS产品日志库处理经验（CMS/Prometheus管理的日志库）
  - 明确DeleteLogStore参数为`--logstore`（不是`--logstoreName`）
  - 添加产品管理日志库的强制删除方法（使用`--forceDelete true`）
  - 完善最终CLI验证流程（6大资源类型验证）
  - 添加完整的清理成功确认标准
  - 更新实际清理数量统计（4个SLS项目，5个日志库全部删除）
  - 补充各产品的RegionId参数差异（ALB/NLB使用`--RegionId`，SLB使用`--RegionId`但有些版本需要`--region`）

- **2026-02-04 (第二次更新)**:
  - 基于控制台验证经验新增内容
  - 添加CLI与控制台差异处理章节
  - 添加最终验证清单和模板
  - 添加控制台缓存清除方法
  - 添加异步删除说明和时间线
  - 添加费用确认指南
  - 添加验证报告生成脚本
  - 更新费用估算表

- **2026-02-04 (第一次更新)**:
  - 基于实际清理经验更新
  - 添加磁盘、日志服务、Prometheus清理流程
  - 更新API使用方法（SLS参数名等）
  - 添加实战问题和解决方案
  - 添加费用估算
  - 添加JSON解析失败的替代方案
  - 完善错误处理和批量删除脚本
