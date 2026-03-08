# 阿里云 ALB Ingress 配置修复指南

## 问题概述

在阿里云 ACK 集群中部署 RAGFlow 时，Ingress 资源创建成功但无法获取 ALB 地址（ADDRESS 字段为空）。

### 症状

```bash
kubectl get ingress ragflow-ingress -n ragflow
NAME              CLASS   HOSTS   ADDRESS   PORTS   AGE
ragflow-ingress   alb     *                 80      10m
```

- Ingress 已创建，但 ADDRESS 字段为空
- Ingress 描述中没有 Events 报错
- ALB Ingress Controller 组件已安装但没有 pods 运行（这是正常的）

## 根本原因分析

### 1. ALB Ingress Controller 工作原理

阿里云的 ALB Ingress Controller 是一个**托管组件**，与传统的 Nginx Ingress Controller 不同：

| 特性 | Nginx Ingress Controller | ALB Ingress Controller |
|------|-------------------------|------------------------|
| 部署方式 | 在集群中运行 Pod | 阿里云托管服务 |
| 流量处理 | 通过 Ingress Pod 转发 | 通过阿里云 ALB 实例 |
| 资源配置 | ConfigMap/Annotation | AlbConfig CRD |
| 计费 | 无额外费用 | ALB 实例按量付费 |

**关键点**：ALB Ingress Controller 不会在集群中创建 pods，它作为阿里云服务运行。

### 2. 问题诊断步骤

#### 检查 ALB Ingress Controller 是否安装

```bash
# 方法 1: 通过 aliyun CLI
aliyun cs GET /clusters
# 检查 meta_data.Addons 中是否包含 "alb-ingress-controller"

# 方法 2: 通过 kubectl
kubectl get svc -n kube-system | grep alb
# 应该能看到 alb-ingress-controller 服务（ClusterIP）
```

**预期结果**：
```json
{"name":"alb-ingress-controller","version":"v2.19.0"}
```

#### 检查 AlbConfig 资源

```bash
kubectl get albconfig -A
```

**问题发现**：`No resources found` - 这是根本原因！

#### 检查 IngressClass 配置

```bash
kubectl get ingressclass alb -o yaml
```

**问题发现**：
```yaml
spec:
  controller: alb.k8s.alibabacloud.com/ingress-controller  # 错误的 controller 名称
  # 缺少 parameters 字段
```

### 3. 核心问题

ALB Ingress Controller 需要以下资源协同工作：

1. **AlbConfig** - 定义 ALB 实例配置（IP 类型、可用区、监听端口等）
2. **IngressClass** - 关联 AlbConfig 和 Ingress 资源
3. **Ingress** - 定义路由规则

**缺少 AlbConfig** 是导致 Ingress 无法获取地址的根本原因。

## 修复步骤

### 方案概述

**推荐方案**：通过 Pulumi StackReference 自动获取 vSwitch IDs

1. `ali` stack 自动创建 2 个不同可用区的 vSwitch
2. `ali_k8s` stack 通过 StackReference 读取 vSwitch IDs
3. 自动创建 AlbConfig 和 Ingress

### 步骤 1: 配置第二个 vSwitch（可选）

如果未配置 `vswitch2.zone`，系统会自动推导一个不同的可用区。

编辑 `Pulumi.ali.yaml`：
```yaml
vswitch:
  zone: cn-shanghai-b
  cidr: 10.0.1.0/24

vswitch2:
  zone: cn-shanghai-e  # 不同可用区（ALB 要求）
  cidr: 10.0.2.0/24
```

### 步骤 2: 部署基础设施

```bash
# 部署 ali stack（包含 2 个 vSwitch）
pulumi up -s ali

# 验证输出包含 vSwitchIds
pulumi stack output -s ali vSwitchIds
```

### 步骤 3: 部署 Kubernetes 资源

```bash
# 部署 ali_k8s stack（自动使用 StackReference 读取 vSwitch IDs）
pulumi up -s ali_k8s
```

**无需手动配置** - AlbConfig 会自动使用从 `ali` stack 读取的 vSwitch IDs。

## 常见错误和解决方案

### 错误 1: ZoneMappings ZoneId 重复

```
Warning  FailedApplyModel  The param of ZoneMappings.2.ZoneId is duplicated.
```

**原因**：两个虚拟交换机在同一个可用区。

**解决**：在不同可用区创建新交换机。

### 错误 2: AlbconfigZeroIngress

```
Normal  AlbconfigZeroIngress  Albconfig has zero related ingress
```

**原因**：AlbConfig 没有关联到 Ingress。

**解决**：确保 IngressClass 的 parameters 字段正确指向 AlbConfig。

### 错误 3: Ingress 创建超时

```
error: 'ragflow-ingress' timed out waiting to be Ready
Ingress .status.loadBalancer field was not updated with a hostname/IP address.
```

**原因**：AlbConfig 不存在或配置错误。

**解决**：按照上述步骤创建 AlbConfig 并修复配置。

## 架构说明

### 自动化部署架构

```
┌─────────────────────────────────────────────────────────────┐
│                    pulumi up -s ali                         │
│                   (基础设施 Stack)                          │
│  - 创建 VPC                                                  │
│  - 创建 vSwitch #1 (cn-shanghai-b, 10.0.1.0/24)            │
│  - 创建 vSwitch #2 (cn-shanghai-e, 10.0.2.0/24) ← NEW!     │
│  - 创建 ACK 集群                                             │
│  - 导出: vSwitchIds[]                                       │
└─────────────────────────────────────────────────────────────┘
                          ↓ StackReference
┌─────────────────────────────────────────────────────────────┐
│                  pulumi up -s ali_k8s                       │
│                (Kubernetes 资源 Stack)                      │
│  - 读取 vSwitchIds from ali stack                          │
│  - 自动创建 AlbConfig (使用 2 个不同可用区的 vSwitch)        │
│  - 自动创建 IngressClass (关联 AlbConfig)                   │
│  - 自动创建 Ingress (路由规则)                              │
└─────────────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────────────┐
│                   阿里云 ALB 服务                            │
│  alb-****.cn-shanghai.alb.aliyuncsslb.com                  │
└─────────────────────────────────────────────────────────────┘
```

### 关键改进

| 方面 | 之前 | 现在 |
|------|------|------|
| vSwitch 创建 | 1 个 | **2 个（不同可用区）** |
| vSwitch ID 配置 | 手动输入 | **自动从 StackReference 读取** |
| 需要手动创建 vSwitch | ✅ 是 | ❌ 否 |
| 易错性 | 高 | 低 |

### ALB Ingress 资源关系

```
┌─────────────────────────────────────────────────────────┐
│                   阿里云 ALB 服务                        │
│  alb-9dhlfnayxyaikxg1kn.cn-shanghai.alb.aliyuncsslb.com │
└─────────────────────────────────────────────────────────┘
                         ↑
                         │ 由 Controller 管理
                         │
┌─────────────────────────────────────────────────────────┐
│              AlbConfig (Kubernetes CRD)                  │
│  - ALB 实例配置（IP 类型、可用区）                        │
│  - 监听器配置（端口、协议）                               │
│  - zoneMappings: [vSwitch-1, vSwitch-2] ← 自动填充       │
└─────────────────────────────────────────────────────────┘
                         ↑
                         │ parameters 引用
                         │
┌─────────────────────────────────────────────────────────┐
│              IngressClass (Kubernetes)                   │
│  - controller: ingress.k8s.alibabacloud/alb             │
│  - parameters.apiGroup: alibabacloud.com                │
│  - parameters.kind: AlbConfig                           │
└─────────────────────────────────────────────────────────┘
                         ↑
                         │ ingressClassName 引用
                         │
┌─────────────────────────────────────────────────────────┐
│                Ingress (Kubernetes)                      │
│  - 路由规则（host, path, backend service）               │
└─────────────────────────────────────────────────────────┘
```

### 与 Nginx Ingress 的对比

| 方面 | Nginx Ingress | ALB Ingress |
|------|--------------|-------------|
| Controller 部署 | 集群内 Pod | 阿里云托管 |
| IngressClass 参数 | 可选 | 必须指定 AlbConfig |
| 负载均衡器类型 | Service LoadBalancer | 阿里云 ALB 实例 |
| 配置资源 | ConfigMap | AlbConfig CRD |
| 自动 DNS | 否 | 是（提供阿里云域名） |

## 参考文档

- [创建并使用ALB Ingress对外暴露服务](https://www.alibabacloud.com/help/zh/ack/ack-managed-and-ack-dedicated/user-guide/create-and-use-alb-ingress-to-expose-services-to-the-public)
- [如何安装、升级和卸载ALB Ingress Controller](https://www.alibabacloud.com/help/zh/ack/ack-managed-and-ack-dedicated/user-guide/manage-the-alb-ingress-controller-1)
- [ALB Ingress Controller 概述](https://help.aliyun.com/zh/ack/product-overview/alb-ingress-controller)

## 最佳实践

1. **预先规划网络**：创建集群时确保 VPC 有至少两个不同可用区的交换机
2. **使用 Infrastructure as Code**：通过 Pulumi/Terraform 管理 AlbConfig，避免手动配置错误
3. **监控 ALB 状态**：定期检查 AlbConfig 的 Events 和 Status
4. **配置 DNS 解析**：将业务域名通过 CNAME 解析到 ALB 域名
5. **启用 HTTPS**：在生产环境中配置证书和 HTTPS 监听

## 成功验证示例

```bash
# 1. 检查 AlbConfig
$ kubectl get albconfig alb -o yaml
status:
  loadBalancer:
    dnsname: alb-9dhlfnayxyaikxg1kn.cn-shanghai.alb.aliyuncsslb.com
    id: alb-9dhlfnayxyaikxg1kn

# 2. 检查 Ingress
$ kubectl get ingress ragflow-ingress -n ragflow
NAME              CLASS   HOSTS   ADDRESS                                                  PORTS   AGE
ragflow-ingress   alb     *       alb-9dhlfnayxyaikxg1kn.cn-shanghai.alb.aliyuncsslb.com   80      22m

# 3. 测试访问
$ curl -I http://alb-9dhlfnayxyaikxg1kn.cn-shanghai.alb.aliyuncsslb.com/
HTTP/1.1 200 OK
```

---

**最后更新**: 2026-02-03
**适用版本**: ACK 1.34.3+, ALB Ingress Controller v2.19.0+
