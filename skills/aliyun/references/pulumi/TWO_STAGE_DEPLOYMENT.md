# RAGFlow 两阶段部署指南

本文档描述如何使用 Pulumi 进行两阶段部署：
1. **ali stack (phase: infra)**: 仅创建 Aliyun 基础设施（VPC、VSwitches、ACK Serverless 集群）
2. **ali_k8s stack (phase: k8s)**: 仅部署 Kubernetes 资源，使用 phase infra 输出的 kubeconfig 和服务端点

## 架构概述

```
┌─────────────────────────────────────────────────────────────┐
│              Pulumi (ali stack - phase 1)                   │
│  ┌──────────────────────────────────────────────────────┐  │
│  │  Aliyun Resources Only                               │  │
│  │  - VPC                                             │  │
│  │  - VSwitches                                       │  │
│  │  - ACK Serverless Cluster (ASK Pro)                  │  │
│  │  - MySQL (如果启用)                                   │  │
│  │  - Elasticsearch (如果启用)                           │  │
│  │  Outputs: kubeconfig, mysql_endpoint, es_endpoint    │  │
│  └──────────────────────────────────────────────────────┘  │
│                           ↓                                 │
│  ┌───────────────────────────────────────────────────┐  │
│  │ Export outputs:                                    │  │
│  │ - kubeconfig → /tmp/ali-kubeconfig.yaml            │  │
│  │ - mysql_endpoint → MYSQL_ENDPOINT env var           │  │
│  │ - es_endpoint → ES_ENDPOINT env var                 │  │
│  └───────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│            Pulumi (ali_k8s stack - phase 2)                 │
│  ┌──────────────────────────────────────────────────────┐  │
│  │  Kubernetes Resources Only                           │  │
│  │  - Read kubeconfig from file                         │  │
│  │  - Read mysql/es endpoints from env vars (optional)  │  │
│  │  - Namespace (ragflow)                              │  │
│  │  - Deployments (RAGFlow, Parser, Deepdoc, etc.)     │  │
│  │  - Services (LoadBalancer/Ingress)                   │  │
│  │  - ConfigMaps, Secrets, PVCs, etc.                  │  │
│  └──────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
```

## 阶段 1: 部署基础设施 (ali stack)

### 1.1 初始化 stack

```bash
cd pulumi_ragflow
pulumi stack init -s ali
```

### 1.2 查看配置

检查 `Pulumi.ali.yaml` 中的配置，确保以下参数已正确设置：
- `phase: infra` - **必须设置**，表示基础设施部署阶段
- `cloud: aliyun`
- `region`: 阿里云区域（如 `cn-shanghai`）
- `vswitch.zone`: 可用区（如 `cn-shanghai-b`）
- `cluster.type`: 集群类型（`AskBasic` 或 `AskPro`）
- `kubernetes.version`: K8s 版本
- `external_mysql: "false"` - 在此阶段创建 MySQL
- `external_es: "false"` - 在此阶段创建 Elasticsearch

**重要**：必须设置 `phase: infra` 才能部署基础设施。

### 1.3 部署基础设施

```bash
pulumi up -s ali
```

这将创建：
- VPC 和 VSwitches
- ACK Serverless Pro 集群
- MySQL（如果 `external_mysql: "false"`）
- Elasticsearch（如果 `external_es: "false"`）

**重要**：Phase 1 不会创建任何 Kubernetes 资源（namespace、deployments、services 等）。

### 1.4 导出输出

```bash
# 导出 kubeconfig
pulumi stack output kubeconfig -s ali > /tmp/ali-kubeconfig.yaml

# 查看其他输出
pulumi stack output mysql_endpoint -s ali
pulumi stack output es_endpoint -s ali
pulumi stack output cluster_name -s ali
pulumi stack output cluster_endpoint -s ali
```

### 1.5 验证集群

```bash
export KUBECONFIG=/tmp/ali-kubeconfig.yaml
kubectl get nodes
kubectl cluster-info
```

## 阶段 2: 部署 Kubernetes 资源 (ali_k8s stack)

### 2.1 初始化 ali_k8s stack

```bash
pulumi stack init -s ali_k8s
```

### 2.2 配置 phase

在 `Pulumi.ali_k8s.yaml` 中设置：

```yaml
config:
  pulumi_ragflow:phase: k8s
  pulumi_ragflow:cloud: existing  # Phase 2 不创建基础设施
```

或者通过命令行设置：

```bash
pulumi config set phase k8s -s ali_k8s
pulumi config set cloud existing -s ali_k8s
```

### 2.3 (可选) 设置外部服务端点

如果 phase 1 创建了 MySQL 和 Elasticsearch，可以将它们的端点传递给 phase 2：

```bash
# 从 phase 1 输出中获取端点
export MYSQL_ENDPOINT=$(pulumi stack output mysql_endpoint -s ali)
export ES_ENDPOINT=$(pulumi stack output es_endpoint -s ali)

# 或手动设置
export MYSQL_ENDPOINT=mysql.internal.example.com
export ES_ENDPOINT=elasticsearch.internal.example.com
```

如果不想使用 phase 1 创建的服务，可以在 `Pulumi.ali_k8s.yaml` 中配置外部服务：

```yaml
config:
  pulumi_ragflow:mysql_host: external-mysql.example.com
  pulumi_ragflow:es_host: external-es.example.com
```

### 2.4 设置 KUBECONFIG

确保 kubeconfig 文件已导出：

```bash
# 如果还没有导出 kubeconfig
pulumi stack output kubeconfig -s ali > /tmp/ali-kubeconfig.yaml

# 设置环境变量（默认会读取 /tmp/ali-kubeconfig.yaml）
export KUBECONFIG=/tmp/ali-kubeconfig.yaml
```

### 2.5 部署 Kubernetes 资源

```bash
pulumi up -s ali_k8s
```

这将部署：
- Namespace (ragflow)
- MySQL Deployment（如果未配置外部 MySQL）
- Redis Deployment（总是创建）
- Elasticsearch（使用 ECK operator，如果未配置外部 ES）
- RAGFlow 部署和所有微服务
- Services 和 Ingress

### 2.6 验证部署

```bash
kubectl get pods -n ragflow
kubectl get svc -n ragflow
```

### 2.7 访问 RAGFlow

根据部署方式，获取服务访问地址：

**ALB Ingress 方式**（默认 for ASK）:
```bash
kubectl get ingress -n ragflow
# 使用配置的域名访问
```

**Gateway API 方式**:
```bash
kubectl get gateway -A
# 使用配置的 gateway hostname 访问
```

## 配置说明

### Phase 1 配置 (Pulumi.ali.yaml)

```yaml
config:
  # Phase MUST be set to "infra" for infrastructure deployment
  pulumi_ragflow:phase: infra

  # Cloud provider: must be "aliyun" for infrastructure deployment
  pulumi_ragflow:cloud: aliyun

  # Aliyun region
  pulumi_ragflow:region: cn-shanghai

  # Cluster configuration
  pulumi_ragflow:cluster:type: AskPro
  pulumi_ragflow:kubernetes.version: 1.28.3-aliyun.1

  # Create internal MySQL and ES in phase 1
  pulumi_ragflow:external_mysql: "false"
  pulumi_ragflow:external_es: "false"

  # Storage configuration
  kubernetes.storage_class: alicloud-disk-alltype
```

### Phase 2 配置 (Pulumi.ali_k8s.yaml)

```yaml
config:
  # Phase 2: must be "k8s" or "2"
  pulumi_ragflow:phase: k8s

  # Cloud provider: "existing" means don't create infrastructure
  pulumi_ragflow:cloud: existing

  # Namespace
  pulumi_ragflow:namespace: ragflow

  # Storage configuration
  kubernetes.storage_class: alicloud-disk-alltype

  # External services (optional - if not set, will create internal services)
  # If MYSQL_ENDPOINT and ES_ENDPOINT env vars are set, they take precedence
  pulumi_ragflow:mysql_host: ""
  pulumi_ragflow:es_host: ""

  # RAGFlow configuration
  pulumi_ragflow:ragflow.replicas: "1"
  pulumi_ragflow:ragflow.image_tag: latest

  # Registry configuration
  pulumi_ragflow:kubernetes.use_public_registry: "false"
  pulumi_ragflow:enterprise_registry: your-registry.cn-shanghai.cr.aliyuncs.com
  pulumi_ragflow:enterprise_registry_username: your-username
```

## 常见问题

### Q1: 如何更新基础设施？

```bash
pulumi up -s ali
```

### Q2: 如何更新 Kubernetes 资源？

```bash
pulumi up -s ali_k8s
```

### Q3: 如何清理资源？

```bash
# 删除 Kubernetes 资源
pulumi destroy -s ali_k8s

# 删除基础设施
pulumi destroy -s ali
```

### Q4: kubeconfig 过期了怎么办？

重新导出 kubeconfig：
```bash
pulumi stack output kubeconfig -s ali > /tmp/ali-kubeconfig.yaml
```

### Q5: 如何查看部署状态？

```bash
# 基础设施状态
pulumi stack status -s ali

# Kubernetes 资源状态
pulumi stack status -s ali_k8s

# Kubernetes 资源详情
kubectl get all -n ragflow
```

### Q6: Phase 1 和 Phase 2 的区别是什么？

**Phase 1 (infra)** - 必须设置 `phase: infra`:
- 只创建 Aliyun 基础设施
- 不创建任何 K8s 资源
- 导出 kubeconfig、mysql_endpoint、es_endpoint

**Phase 2 (k8s)** - 必须设置 `phase: k8s`:
- 从文件读取 kubeconfig
- 从环境变量读取服务端点（可选）
- 只创建 K8s 资源（namespace、deployments、services 等）
- 不创建任何基础设施

### Q7: 能否在 Phase 2 创建内部 MySQL/ES？

可以。如果在 Phase 2 配置中设置：
- `mysql_host: ""` (空字符串) → 在 Phase 2 创建 MySQL
- `es_host: ""` (空字符串) → 在 Phase 2 创建 Elasticsearch

或者在 Phase 1 配置中设置 `external_mysql: "true"` 和 `external_es: "true"`，这样 Phase 1 就不会创建这些服务，Phase 2 会创建。

## 输出引用

### Phase 1 输出 (ali stack)

| 输出名称 | 说明 | 获取命令 |
|---------|------|----------|
| `kubeconfig` | Kubeconfig 内容 | `pulumi stack output kubeconfig -s ali` |
| `cluster_name` | 集群名称 | `pulumi stack output cluster_name -s ali` |
| `cluster_endpoint` | 集群 API endpoint | `pulumi stack output cluster_endpoint -s ali` |
| `vpc_id` | VPC ID | `pulumi stack output vpc_id -s ali` |
| `mysql_endpoint` | MySQL endpoint (如果启用) | `pulumi stack output mysql_endpoint -s ali` |
| `es_endpoint` | Elasticsearch endpoint (如果启用) | `pulumi stack output es_endpoint -s ali` |

### Phase 2 输出 (ali_k8s stack)

| 输出名称 | 说明 | 获取命令 |
|---------|------|----------|
| `namespace_name` | Kubernetes namespace | `pulumi stack output namespace_name -s ali_k8s` |
| `mysql_deployment_name` | MySQL deployment 名称 | `pulumi stack output mysql_deployment_name -s ali_k8s` |
| `redis_deployment_name` | Redis deployment 名称 | `pulumi stack output redis_deployment_name -s ali_k8s` |
| `es_deployment_name` | Elasticsearch deployment 名称 | `pulumi stack output es_deployment_name -s ali_k8s` |

## 环境变量

Phase 2 支持以下环境变量（可选）：

| 环境变量 | 说明 | 来源 |
|---------|------|------|
| `KUBECONFIG` | Kubeconfig 文件路径 | 默认: `/tmp/ali-kubeconfig.yaml` |
| `MYSQL_ENDPOINT` | MySQL 服务端点 | 可选，从 Phase 1 输出或手动设置 |
| `ES_ENDPOINT` | Elasticsearch 服务端点 | 可选，从 Phase 1 输出或手动设置 |

## 故障排查

### 问题：无法连接到集群

**解决方案**：
1. 检查 kubeconfig 是否正确导出：
   ```bash
   pulumi stack output kubeconfig -s ali | head -20
   ```

2. 验证 kubeconfig 中的集群 endpoint 是否可访问：
   ```bash
   kubectl cluster-info
   ```

3. 检查安全组规则是否允许访问：
   ```bash
   # 阿里云控制台 → VPC → 安全组
   # 确保允许 6443 端口（Kubernetes API Server）
   ```

### 问题：Phase 2 无法找到 MySQL/ES

**解决方案**：
1. 检查是否设置了环境变量：
   ```bash
   echo $MYSQL_ENDPOINT
   echo $ES_ENDPOINT
   ```

2. 如果没有设置，检查配置文件：
   ```bash
   pulumi config get mysql_host -s ali_k8s
   pulumi config get es_host -s ali_k8s
   ```

3. 如果都是空的，Phase 2 会创建内部 MySQL/ES

### 问题：Pod 无法启动

**解决方案**：
1. 检查节点状态：
   ```bash
   kubectl get nodes
   ```

2. 查看 Pod 事件：
   ```bash
   kubectl describe pod <pod-name> -n ragflow
   ```

3. 检查 PVC 状态：
   ```bash
   kubectl get pvc -n ragflow
   ```

### 问题：phase 配置不生效

**解决方案**：
1. 检查 phase 配置：
   ```bash
   pulumi config get phase -s ali_k8s
   ```
   应该显示 `k8s` 或 `2`

2. 如果没有设置，使用以下命令设置：
   ```bash
   pulumi config set phase k8s -s ali_k8s
   ```

## 技术细节

### Phase 配置

项目使用 `phase` 配置来控制部署行为：

- **phase: "infra"** (必须设置)：
  - 只部署基础设施（VPC、VSwitches、ACK 集群）
  - 导出 kubeconfig 和服务端点
  - 不创建任何 K8s 资源
  - 适用于 ali stack

- **phase: "k8s"**：
  - 只部署 K8s 资源
  - 从文件读取 kubeconfig
  - 从环境变量读取服务端点（可选）
  - 适用于 ali_k8s stack

### 服务端点传递方式

Phase 1 → Phase 2 的服务端点传递有两种方式：

1. **环境变量方式**（推荐）：
   ```bash
   export MYSQL_ENDPOINT=$(pulumi stack output mysql_endpoint -s ali)
   export ES_ENDPOINT=$(pulumi stack output es_endpoint -s ali)
   pulumi up -s ali_k8s
   ```

2. **配置文件方式**：
   ```yaml
   # Pulumi.ali_k8s.yaml
   config:
     pulumi_ragflow:mysql_host: mysql.ragflow.svc.cluster.local
     pulumi_ragflow:es_host: elasticsearch.ragflow.svc.cluster.local
   ```

### 文件结构

```
pulumi_ragflow/
├── main.go              # 主程序，包含 phase 1 和 phase 2 逻辑
│                       # Phase 1: 只创建基础设施
│                       # Phase 2: 只创建 K8s 资源
├── types.go             # 类型定义
├── aliyun.go            # Aliyun provider 实现
├── aliyun_helpers.go    # Aliyun 辅助函数
├── aliyun_managed_k8s.go # ACK 集群创建
├── Pulumi.yaml          # 通用配置
├── Pulumi.ali.yaml      # ali stack 配置 (phase 1)
├── Pulumi.ali_k8s.yaml  # ali_k8s stack 配置 (phase 2)
└── TWO_STAGE_DEPLOYMENT.md # 本文档
```

## 参考文档

- [Pulumi Configuration](https://www.pulumi.com/docs/concepts/config/)
- [Pulumi Stack References](https://www.pulumi.com/docs/guides/stacks/references/)
- [Pulumi Aliyun Provider](https://www.pulumi.com/registry/packages/alicloud/api-docs/)
- [ACK Serverless 文档](https://help.aliyun.com/zh/ack/serverless-kubernetes/user-guide/ask-overview)
