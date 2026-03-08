# ROS 模板规格说明文档

## 概述

`pulumi_ragflow/ali_ros_ragflow.yaml` 是在阿里云上使用 ROS (Resource Orchestration Service) 部署 RAGFlow 栈的模板。

### 架构说明

该模板通过以下步骤部署完整的 RAGFlow 环境：

1. **基础设施层 (ROS)**: 创建 VPC、vSwitch、ACK/ASK 集群、OSS、RAM 用户等阿里云资源
2. **应用层 (Pulumi Job)**: 在 K8s 集群中运行 Job，使用 Pulumi 部署 RAGFlow 应用及依赖服务

### 部署流程

```
ROS Stack 创建
├── 基础资源
│   ├── VPC & vSwitch
│   ├── ACK/ASK 集群
│   ├── OSS Bucket & RAM User
│   ├── RDS MySQL (可选)
│   └── Elasticsearch 实例 (可选)
└── 应用部署
    ├── ConfigMap (ragflow-config)
    ├── Secret (oss-ak-sk)
    ├── RBAC (ServiceAccount, ClusterRole, ClusterRoleBinding)
    └── Job (pulumi-go-deploy-job) → 部署 K8s 资源
```

### Pulumi 配置文件

- `Pulumi.ali.yaml`: 基础设施层配置 (Phase 1: infra)
- `Pulumi.ali_k8s.yaml`: K8s 应用层配置 (Phase 2: k8s)

---

## ROS 参数到 Pulumi 配置映射

### 1. 基础设施配置

| ROS参数 | Pulumi配置项 | 说明 | 可选值/默认值 |
|--------|-------------|------|-------------|
| **RegionId** | `pulumi_ragflow:region` | 阿里云区域 | cn-shanghai, cn-beijing 等 |
| **ZoneId** + **ZoneId2** | `pulumi_ragflow:zones` | 可用区列表 (逗号分隔) | 如: cn-shanghai-b,cn-shanghai-e |

### 2. 集群配置

| ROS参数 | Pulumi配置项 | 说明 | 可选值/默认值 |
|--------|-------------|------|-------------|
| - | `pulumi_ragflow:cluster.type` | 集群类型 | AckPro, AckBasic, AckProAuto, AskPro, AskBasic |
| - | `pulumi_ragflow:kubernetes.version` | K8s 版本 | 1.34.3-aliyun.1 |
| - | `pulumi_ragflow:kubernetes.pod_cidr` | Pod CIDR | 10.1.0.0/16 |
| - | `pulumi_ragflow:kubernetes.master_instance_types` | Master 实例规格 | ecs.c6.large |

**支持的集群类型** (`cluster.type`):

| 类型 | 说明 | 需要 PodCidr | 需要 LoginPassword | 需要 Worker 节点 | 配额 |
|------|------|-------------|-------------------|------------------|------|
| AckBasic | ACK 托管集群基础版 | 是 | 是 | 是 | TBD |
| AckPro | ACK 托管集群 Pro 版 | 是 | 是 | 是 | 100 |
| AckProAuto | ACK Pro + 智能托管 | 是 | 是 | 是 | 100 |
| AskBasic | ACK Serverless 基础版 | 否 | 否 | 否 | 2 |
| AskPro | ACK Serverless Pro 版 | 否 | 否 | 否 | 100 |

### 3. 付费配置

| ROS参数 | Pulumi配置项 | 说明 | 可选值 |
|--------|-------------|------|--------|
| **PayType** | `pulumi_ragflow:payment_type` | 付费类型 | PostPaid (按量付费), PrePaid (包年包月) |
| **PayPeriodUnit** | `pulumi_ragflow:payment_period_unit` | 付费周期单位 | Month, Year |
| **PayPeriod** | `pulumi_ragflow:payment_period` | 付费时长 (1-9月) | 1,2,3,4,5,6,7,8,9 |

**付费类型映射**:

| 配置值 | MySQL InstanceChargeType | ES PaymentType |
|--------|-------------------------|----------------|
| PostPaid | Postpaid | PayAsYouGo |
| PrePaid | Prepaid | Subscription |

### 4. MySQL 配置

| ROS参数 | Pulumi配置项 | 说明 | 可选值/默认值 |
|--------|-------------|------|-------------|
| **RdsInstanceClass** | `pulumi_ragflow:mysql_instance_class` | RDS 实例规格 | rds.mysql.s2.large 等 |
| **RdsInstanceStorage** | `pulumi_ragflow:mysql_storage` | RDS 存储大小 (GB) | 20-2000 |
| **RdsOption** (新增) | `pulumi_ragflow:external_mysql` | MySQL 部署方式 | DeployInK8s (K8s内), BuyRds (购买RDS) |

**注意**: 当 `external_mysql=false` (DeployInK8s) 时，RDS 实例仍会被创建用于数据持久化。

### 5. Elasticsearch 配置

| ROS参数 | Pulumi配置项 | 说明 | 可选值/默认值 |
|--------|-------------|------|-------------|
| **EsOption** | `pulumi_ragflow:external_es` | ES 部署方式 | DeployOnAcs (K8s内), BuyEsCluster (购买ES实例) |
| **EsInstanceSpec** | `pulumi_ragflow:elasticsearch.node_spec` | ES 实例规格 | elasticsearch.sn1ne.large.new (默认) |
| **EsInstanceNum** | `pulumi_ragflow:elasticsearch.node_amount` | ES 节点数 | 3,5,7 |
| **EsStorage** | `pulumi_ragflow:es_storage` | ES 存储 (PVC) | 50Gi, 100Gi, 200Gi |
| **ElasticSearchInstanceNodeAmount** | `pulumi_ragflow:elasticsearch.node_amount` | ES 实例节点数 (阿里云) | 2-50 |
| **ElasticSearchInstanceDiskSize** | `pulumi_ragflow:elasticsearch.disk_size` | ES 实例磁盘 (GB) | 20-6144 |
| **ElasticSearchInstancePassword** | `pulumi_ragflow:elasticsearch.password` | ES 密码 | 8-32字符,包含大小写/数字/特殊字符 |

**ES 实例规格配置** (当 `EsOption=BuyEsCluster` 时):

**注意**: `EsCpuNum` 已废弃,使用 `EsInstanceSpec` 替代,以符合 Pulumi alicloud elasticsearch SDK 要求。

```yaml
pulumi_ragflow:elasticsearch.version: 8.13_with_X-Pack
pulumi_ragflow:elasticsearch.node_spec: elasticsearch.sn1ne.large.new
pulumi_ragflow:elasticsearch.node_amount: 3
pulumi_ragflow:elasticsearch.disk_size: 20
pulumi_ragflow:elasticsearch.disk_type: cloud_essd
pulumi_ragflow:elasticsearch.disk_size_performance_level: PL1
pulumi_ragflow:elasticsearch.kibana_spec: elasticsearch.sn1ne.large
pulumi_ragflow:elasticsearch.kibana_amount: 1
pulumi_ragflow:elasticsearch.kibana_disk: 0
```

### 6. OSS 配置

| ROS参数 | Pulumi配置项 | 说明 | 可选值/默认值 |
|--------|-------------|------|-------------|
| - (自动创建) | `pulumi_ragflow:s3_endpoint` | OSS 端点 (自动检测) | https://oss-{region}.aliyuncs.com |
| - (自动创建) | `pulumi_ragflow:s3_bucket` | OSS Bucket 名 | 使用 StackName |
| - (RAM用户) | `pulumi_ragflow:s3_access_key` | OSS 访问密钥 | 从 RAM User 自动获取 |
| - (RAM用户) | `pulumi_ragflow:s3_secret_key` | OSS 访问密钥 | 从 RAM User 自动获取 |
| - (自动) | `pulumi_ragflow:storage_impl` | 存储类型 | OSS (自动检测) |

### 7. K8s 存储配置

| ROS参数 | Pulumi配置项 | 说明 | 可选值/默认值 |
|--------|-------------|------|-------------|
| - | `kubernetes.storage_class` | StorageClass (必需) | alicloud-disk-topology-alltype (ACK/ASK) |

**最小 PVC 大小**:
- MySQL: 20Gi (阿里云限制)
- Elasticsearch: 20Gi
- Redis: 100Gi (模板中)
- RabbitMQ: 100Gi (模板中)

### 8. RAGFlow 应用配置

| ROS参数 | Pulumi配置项 | 说明 | 可选值/默认值 |
|--------|-------------|------|-------------|
| - | `pulumi_ragflow:namespace` | 部署命名空间 | default (默认) |
| - | `pulumi_ragflow:ragflow.image_tag` | RAGFlow 镜像标签 | latest |
| - | `pulumi_ragflow:ragflow.replicas` | RAGFlow 副本数 | 1 |
| - | `pulumi_ragflow:ragflow_secret_key` | 会话签名密钥 | DOnghtfiCeriTENdywhERlEtivOLicuL |

---

## 输出值

ROS 模板输出:

| 输出键 | 说明 | 来源 |
|--------|------|------|
| Url | RAGFlow 服务访问地址 (对应 Pulumi `gateway_address` 输出) | JobApplication.WaitUntilData |

**部署流程**:
1. ROS 模板启动一个 Job (`pulumi-go-deploy-job`)
2. Job 依次部署两个 Pulumi stacks:
   - `ali` - 基础设施层 (VPC, vSwitch, ACK/ASK 集群等)
   - `ali_k8s` - K8s 应用层 (RAGFlow 及依赖服务)
3. Job 执行 `pulumi stack output gateway_address -s ali_k8s` 获取网关地址
4. ROS 模板通过 `JobApplication.WaitUntilData` 捕获输出

**手动获取输出值**:
```bash
# 方法1: 通过 Pulumi 命令获取
pulumi stack output gateway_address -s ali_k8s

# 方法2: 查看 Job 日志
kubectl logs -n default job/pulumi-go-deploy-job

# 方法3: 查看 ROS 栈输出
aliyun ros GetStack --Region <region-id> --StackName <stack-name>
```

---

## 依赖关系

### 资源依赖顺序

```
VpcModule (VPC & vSwitch)
├── AcsCluster (ACK/ASK)
├── DBInstance (RDS MySQL)
├── ElasticSearchInstance (可选)
├── OSSBucket
│   └── OSSRamUser
│       └── AccessKey
└── RagflowApplication (ConfigMap, Secret, RBAC)
    └── JobApplication (Pulumi 部署 Job)
```

### 条件资源

- **ESPVCApplication**: 仅当 `EsOption=DeployOnAcs` 时创建
- **ElasticSearchInstance**: 仅当 `EsOption=BuyEsCluster` 时创建

---

## 注意事项

### 安全性

1. **密钥管理**: OSS AccessKey/Secret 通过 RAM User 和 AccessKey 资源自动创建
2. **密码要求**: Elasticsearch 密码必须满足复杂度要求 (8-32字符, 包含大小写/数字/特殊字符)

### 网络配置

1. **多可用区**: 支持双可用区部署以提高可用性
2. **CIDR 冲突**: Service CIDR 不能与 VPC 及已有 K8s 集群网段重复
3. **安全组**: RDS 安全组自动配置 Service CIDR 和 VPC CIDR 白名单

### 存储限制

1. **最小存储**: 阿里云 PVC 最小 20Gi
2. **StorageClass**: 必须配置与集群匹配的 StorageClass
3. **ESSD 类型**: Elasticsearch 实例必须使用 `cloud_essd`

---

## 配置文件示例

### Pulumi.ali_ros_ragflow.yaml

需要创建此文件用于 ROS 部署:

```yaml
encryptionsalt: v1:...
config:
  pulumi_ragflow:cloud: aliyun
  pulumi_ragflow:phase: k8s
  pulumi_ragflow:region: cn-shanghai
  pulumi_ragflow:zones: cn-shanghai-b,cn-shanghai-e
  kubernetes.storage_class: alicloud-disk-topology-alltype
  pulumi_ragflow:namespace: default
  pulumi_ragflow:cluster.type: AskPro
  pulumi_ragflow:kubernetes.version: 1.34.3-aliyun.1
  pulumi_ragflow:kubernetes.service_cidr: 172.16.0.0/16
  pulumi_ragflow:kubernetes.pod_cidr: 10.1.0.0/16
  pulumi_ragflow:vpc_cidr: 192.168.0.0/16
  pulumi_ragflow:vswitch_cidrs: "192.168.0.0/24,192.168.1.0/24"
  pulumi_ragflow:payment_type: PostPaid
  pulumi_ragflow:external_mysql: "false"
  pulumi_ragflow:external_es: "false"
  # Elasticsearch 配置 (K8s 内部署)
  pulumi_ragflow:elasticsearch.version: 8.13_with_X-Pack
  pulumi_ragflow:elasticsearch.node_spec: elasticsearch.sn1ne.large.new
  pulumi_ragflow:elasticsearch.node_amount: "3"
  pulumi_ragflow:elasticsearch.disk_size: "20"
  pulumi_ragflow:elasticsearch.disk_type: cloud_essd
  pulumi_ragflow:elasticsearch.disk_size_performance_level: PL1
  # S3/OSS 配置 (从环境变量传入)
  pulumi_ragflow:s3_endpoint: ""  # 从 Job 环境变量获取
  pulumi_ragflow:s3_bucket: ""    # 从 Job 环境变量获取
  pulumi_ragflow:s3_access_key: ""  # 从 Secret 获取
  pulumi_ragflow:s3_secret_key: ""  # 从 Secret 获取
```

---

## ROS 模板与 Pulumi 配置参数对比分析

本文节详细对比分析 ROS 模板 (`ali_ros_ragflow.yaml`)、Pulumi 基础设施配置 (`Pulumi.ali.yaml`) 和 Pulumi K8s 资源配置 (`Pulumi.ali_k8s.yaml`) 之间的参数差异。

---

## ROS 模板与 Pulumi 参数对比表

| ROS参数 | Pulumi配置项 | 说明 | ROS可用值/Pulumi示例值 |
|--------|-------------|------|---------------------|
| **网络配置** | | | |
| `ZoneId` + `ZoneId2` | `zones` | 可用区列表 (逗号分隔) | ROS: cn-shanghai-b + cn-shanghai-e<br>Pulumi: cn-shanghai-b,cn-shanghai-e |
| `VpcCidrBlock` | `vpc_cidr` | VPC IPv4 网段 | 192.168.0.0/16 |
| `VSwitchCidrBlock` + `VSwitchCidrBlock2` | `vswitch_cidrs` | vSwitch 子网网段列表 | ROS: 192.168.0.0/24 + 192.168.1.0/24<br>Pulumi: 192.168.0.0/24,192.168.1.0/24 |
| `ServiceCidr` | `kubernetes.service_cidr` | Kubernetes 服务网段 | 172.16.0.0/16 |
| **付费配置** | | | |
| `PayType` | `payment_type` | 付费类型 | PostPaid (按量付费), PrePaid (包年包月) |
| `PayPeriod` | `payment_period` | 付费时长 (1-9月) | 1,2,3,4,5,6,7,8,9 |
| `PayPeriodUnit` | `payment_period_unit` | 付费周期单位 | Month, Year |
| **Elasticsearch配置** | | | |
| `EsOption` | `external_es` | ES 部署方式 | ROS: DeployOnAcs (K8s内), BuyEsCluster (购买ES)<br>Pulumi: "false" (K8s内), "true" (外部ES) |
| `EsInstanceSpec` | `elasticsearch.node_spec` | ES 实例规格 | elasticsearch.sn1ne.large.new, elasticsearch.sn1ne.xlarge.new 等 |
| `EsInstanceNum` | `elasticsearch.node_amount` | ES 节点数量 | 3,5,7 (K8s内) / 2-50 (云服务) |
| `EsStorage` | `es_storage` | ES 存储 (PVC) | 50Gi, 100Gi, 200Gi |
| `ElasticSearchInstanceNodeAmount` | `elasticsearch.node_amount` | ES 实例节点数 (云服务) | 2-50 |
| `ElasticSearchInstanceDiskSize` | `elasticsearch.disk_size` | ES 实例磁盘 (GB) | 20-6144 |
| `ElasticSearchInstancePassword` | `elasticsearch.password` | ES 密码 | 8-32字符,包含大小写/数字/特殊字符 |
| **MySQL配置** | | | |
| `RdsInstanceClass` | (代码中配置) | MySQL 实例规格 | rds.mysql.s2.large 等 |
| `RdsInstanceStorage` | `mysql.disk_size` | MySQL 存储大小 (GB) | 20-2000 |
| **OSS配置** | | | |
| (自动创建) | `s3_endpoint` | OSS 端点 (自动检测) | https://oss-{region}.aliyuncs.com |
| (自动创建) | `s3_bucket` | OSS Bucket 名 | 使用 StackName |
| (RAM用户) | `s3_access_key` | OSS 访问密钥 | 从 RAM User 自动获取 |
| (RAM用户) | `s3_secret_key` | OSS 访问密钥 | 从 RAM User 自动获取 |

### 说明

#### ROS 模板独有的参数
这些参数仅在 ROS 模板中存在,主要用于阿里云控制台交互:
- **网络配置类**: `ZoneId`, `ZoneId2` - 对应 Pulumi 中的 `zones` 数组
- **云服务配置**: `ElasticSearchInstancePassword` - 用于购买阿里云 ES 服务时的配置

#### Pulumi 配置独有的参数
这些参数仅在 Pulumi 配置文件中存在,提供更细粒度的控制:
- **云服务商认证**: `alicloud.accessKey`, `alicloud.secretKey`
- **Kubernetes 详细配置**: `cluster.type`, `kubernetes.version`, `kubernetes.pod_cidr`, `kubernetes.master_instance_types` 等
- **Elasticsearch 详细配置**: `elasticsearch.version`, `elasticsearch.node_spec`, `elasticsearch.disk_type` 等
- **存储配置**: `storage_class`, `mysql_storage`, `rabbitmq.disk_size` 等
- **应用配置**: `namespace`, `ragflow.replicas`, `ragflow.image_tag`, `deepdoc.hardware`, `deepdoc.gpu_model_series` 等
- **网关配置**: `gateway_enable_https`, `gateway_tls_cert`, `gateway_tls_key`

#### 已移除/替换的参数
以下参数已从 ROS 模板中移除或替换:
- `VpcOption`, `VpcId`, `VSwitchId`, `VSwitchId2` - VPC 和 vSwitch 配置 (移至 Pulumi Go 代码)
- `VpcCidrBlock`, `VSwitchCidrBlock`, `VSwitchCidrBlock2` - CIDR 网段配置 (移至 Pulumi Go 代码)
- `ServiceCidr` - Kubernetes 服务网段 (移至 Pulumi Go 代码)
- `EsCpuNum` → `EsInstanceSpec` - **已替换**: ES CPU 核心数已更改为 ES 实例规格,以符合 Pulumi alicloud elasticsearch SDK 要求
- `GpuMaxPodNum`, `GpuReleaseTime` - GPU 配置 (移至 Pulumi Go 代码)
- `UserIp` - Kibana 访问白名单 IP (已删除,不再需要用户配置)

---

## Pulumi.ali.yaml (基础设施阶段) 详细配置

### Kubernetes 集群详细配置

| 配置项 | 说明 | 示例值 |
|--------|------|--------|
| `cloud` | 云提供商类型 | aliyun |
| `phase` | 部署阶段 | infra |
| `region` | 阿里云区域 | cn-shanghai |
| `zones` | 多 AZ 部署可用区列表 (逗号分隔) | cn-shanghai-b,cn-shanghai-e |
| `cluster.type` | 集群类型 | AskPro, AckPro, AckProAuto 等 |
| `kubernetes.version` | K8s 版本 | 1.34.3-aliyun.1 |
| `kubernetes.service_cidr` | 服务 CIDR | 172.16.0.0/16 |
| `kubernetes.pod_cidr` | Pod CIDR (仅 ACK) | 10.1.0.0/16 |
| `kubernetes.master_instance_types` | 主节点实例规格 | ecs.c6.large |
| `kubernetes.master_disk_category` | 主节点磁盘类型 | cloud_essd |
| `kubernetes.master_disk_size` | 主节点磁盘大小 (GB) | 120 |

**集群类型说明**:
- `AckBasic`: ACK 托管集群基础版 (需要 PodCidr, LoginPassword, Worker 节点)
- `AckPro`: ACK 托管集群 Pro 版 (需要 PodCidr, LoginPassword, Worker 节点)
- `AckProAuto`: ACK Pro + 智能托管模式 (版本由阿里云自动管理)
- `AskBasic`: ACK Serverless 基础版 (无需 PodCidr, LoginPassword, Worker 节点)
- `AskPro`: ACK Serverless Pro 版 (无需 PodCidr, LoginPassword, Worker 节点)

### Elasticsearch 详细配置

| 配置项 | 说明 | 示例值 |
|--------|------|--------|
| `elasticsearch.version` | ES 版本 | 8.13_with_X-Pack |
| `elasticsearch.node_spec` | 数据节点规格 | elasticsearch.sn1ne.large.new |
| `elasticsearch.node_amount` | 数据节点数量 | 3 |
| `elasticsearch.disk_size` | 每节点磁盘大小 (GB) | 20 |
| `elasticsearch.disk_type` | 磁盘类型 | cloud_essd |
| `elasticsearch.disk_size_performance_level` | ESSD 性能等级 | PL0, PL1, PL2, PL3 |
| `elasticsearch.kibana_spec` | Kibana 节点规格 | elasticsearch.sn1ne.large |
| `elasticsearch.kibana_amount` | Kibana 节点数量 | 1 |
| `elasticsearch.kibana_disk` | Kibana 磁盘大小 (必须为0) | 0 |

**ESSD 性能等级说明**:
- `PL0`: 单盘随机 IOPS 最高 10,000 (基准性能)
- `PL1`: 单盘随机 IOPS 最高 50,000 (推荐)
- `PL2`: 单盘随机 IOPS 最高 100,000 (高性能)
- `PL3`: 单盘随机 IOPS 最高 1,000,000 (超高性能)

##### 统一付费配置

| 配置项 | 说明 | 可选值 |
|--------|------|--------|
| `payment_type` | 统一付费类型 | PostPaid, PrePaid |
| `payment_period` | 付费时长 (仅 PrePaid) | 1-9, 12, 24, 36 |
| `payment_period_unit` | 付费周期单位 (仅 PrePaid) | Month, Year |

**付费类型映射**:
| 配置值 | MySQL InstanceChargeType | ES PaymentType |
|--------|-------------------------|----------------|
| PostPaid | Postpaid | PayAsYouGo |
| PrePaid | Prepaid | Subscription |

#### Pulumi.ali_k8s.yaml (K8s 资源阶段) 独有参数

##### 部署依赖

| 配置项 | 说明 |
|--------|------|
| `depends_on_stack` | 依赖的基础设施栈名称 (如 "ali") |

##### Kubernetes 应用配置

| 配置项 | 说明 | 示例值 |
|--------|------|--------|
| `namespace` | K8s 命名空间 | ragflow |
| `ragflow.replicas` | RAGFlow 副本数 | 1 |
| `ragflow.image_tag` | RAGFlow 镜像标签 | latest |
| `parser.replicas` | 解析器副本数 | 1 |
| `deepdoc.replicas` | DeepDoc 服务副本数 | 1 |
| `ragflow.image_tag` | DeepDoc 镜像标签 | latest |
| `deepdoc.hardware` | DeepDoc 硬件类型 | cpu, gpu |
| `deepdoc.gpu_model_series` | GPU 型号系列 | T4, V100, A10 |

##### 外部服务访问配置

| 配置项 | 说明 | 示例值 |
|--------|------|--------|
| `es_host` | Elasticsearch 主机地址 | elasticsearch-es-http |
| `es_port` | Elasticsearch 端口 | 9200 |
| `es_protocol` | Elasticsearch 协议 | https |
| `es_password` | Elasticsearch 密码 | - |
| `mysql_host` | MySQL 主机地址 | mysql |
| `mysql_password` | MySQL 密码 | - |

##### 存储配置

| 配置项 | 说明 | 示例值 |
|--------|------|--------|
| `mysql_storage` | MySQL PVC 存储大小 | 20Gi |
| `rabbitmq.disk_size` | RabbitMQ PVC 存储大小 | 20Gi |
| `storage_class` | StorageClass 名称 | alicloud-disk-alltype |

##### 对象存储配置

| 配置项 | 说明 | 示例值 |
|--------|------|--------|
| `s3_bucket` | OSS Bucket 名称 | ragflow-prod |
| `s3_region` | OSS 所在区域 | cn-shanghai |
| `s3_endpoint` | OSS 端点 | http://oss-cn-shanghai-internal.aliyuncs.com |
| `s3_access_key` | OSS 访问密钥 ID | - |
| `s3_secret_key` | OSS 访问密钥 Secret | - |

##### 镜像仓库配置

| 配置项 | 说明 | 示例值 |
|--------|------|--------|
| `kubernetes.use_public_registry` | 是否使用公共镜像仓库 | true, false |
| `enterprise_registry` | 企业私有仓库地址 | infiniflow-registry.cn-shanghai.cr.aliyuncs.com |
| `enterprise_registry_username` | 私有仓库用户名 | infiniflow |
| `enterprise_registry_password` | 私有仓库密码 | - |

##### 网关 HTTPS/TLS 配置

| 配置项 | 说明 | 格式 |
|--------|------|------|
| `gateway_enable_https` | 启用 HTTPS 监听器 | true, false |
| `gateway_tls_cert` | TLS 证书 (PEM 格式) | -----BEGIN CERTIFICATE----- |
| `gateway_tls_key` | TLS 私钥 (PEM 格式) | -----BEGIN RSA PRIVATE KEY----- |

##### GPU 配置

| 配置项 | 说明 | 示例值 |
|--------|------|--------|
| `use_knative_gpu` | 使用 Knative GPU | true, false |

---

## 关键差异总结

### 设计理念差异

**ROS 模板**:
- ✅ 面向阿里云控制台用户
- ✅ 提供友好的 UI 下拉菜单和参数验证
- ✅ 支持条件显示和依赖关系
- ✅ 内置参数校验和错误提示
- ❌ 不支持版本控制和代码审查
- ❌ 难以实现自动化部署流水线

**Pulumi 配置**:
- ✅ 面向 DevOps/开发人员
- ✅ 支持基础设施即代码 (IaC)
- ✅ 可集成到 CI/CD 流水线
- ✅ 支持版本控制和代码审查
- ✅ 更细粒度的资源控制
- ✅ 支持多环境/多栈管理
- ❌ 需要命令行操作
- ❌ 学习曲线较陡

### 配置粒度差异

| 维度 | ROS 模板 | Pulumi 配置 |
|------|----------|-------------|
| **网络配置** | 支持新建/复用 VPC 和交换机 | 代码中控制,支持动态资源创建 |
| **集群配置** | 简化配置,仅核心参数 | 完整控制所有 K8s 集群参数 |
| **ES 配置** | 分类配置 (K8s 内/云服务) | 统一配置,自动适配部署方式 |
| **应用配置** | 基础配置 | 详细的 K8s 资源配置 (副本、镜像、存储等) |
| **密钥管理** | 通过 RAM 用户自动创建 | 支持外部密钥或自动创建 |
| **GPU 配置** | 简单的副本和释放时间 | 详细的 GPU 型号、硬件类型选择 |

### 使用场景建议

**使用 ROS 模板的场景**:
- 通过阿里云控制台手动部署
- 快速原型验证
- 不熟悉命令行的用户
- 单次部署,无需版本控制

**使用 Pulumi 配置的场景**:
- 生产环境自动化部署
- 需要版本控制和代码审查
- 多环境/多区域部署
- 集成到 CI/CD 流水线
- 需要细粒度控制资源
- 团队协作开发

---

## 待办事项

- [ ] 创建 `Pulumi.ali_ros_ragflow.yaml` 配置文件模板
- [ ] 完善 ROS 模板中的 Job 环境变量注入逻辑
- [ ] 验证 ES 集群参数映射完整性
- [ ] 添加 RdsOption 参数到 ROS 模板
- [ ] 完善输出值获取逻辑 (Kibana URL, RAGFlow URL)
- [ ] 更新 main.go 中的配置读取逻辑以支持 ROS 环境变量
