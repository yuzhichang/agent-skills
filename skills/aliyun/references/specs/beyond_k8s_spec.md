# RAGFlow 多云基础设施部署规格文档

## 1. 概述

本文档描述如何将现有的 Pulumi Kubernetes 部署扩展为支持公有云基础设施资源的全栈部署方案。

### 1.1 背景

当前 `main.go` 已实现在 Kubernetes 集群内部署云原生资源（Gateway、Deployment、Service 等）。本规格将其改造为：

1. **公有云模式**：在阿里云/GCP 上创建完整的基础设施（K8s 集群、MySQL、ES）
2. **开发模式**：在已有的自管理 K8s 集群上部署应用资源

### 1.2 目标资源

#### 阿里云（Alibaba Cloud）
- **K8s 集群**：ASK (ACK Serverless Kubernetes)
- **MySQL**：RDS for MySQL (当 `external_mysql: true`)
- **Elasticsearch**：阿里云 ES (当 `external_es: true`)
- **网络**：VPC + VSwitch
- **Region**：默认 `cn-shanghai`

#### 谷歌云（Google Cloud Platform）- 待实现
- **K8s 集群**：GKE (Google Kubernetes Engine)
- **MySQL**：Cloud SQL
- **ES**：自行管理或使用第三方服务

### 1.3 架构图

```
┌─────────────────────────────────────────────────────────────┐
│                         Pulumi 程序                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐      │
│  │  alicloud.go │  │    gcp.go    │  │  main.go     │      │
│  │  (阿里云资源) │  │  (谷歌云资源) │  │  (编排入口)   │      │
│  └──────────────┘  └──────────────┘  └──────────────┘      │
└─────────────────────────────────────────────────────────────┘
         │                    │                    │
         ▼                    ▼                    ▼
┌─────────────────┐  ┌──────────────┐  ┌──────────────────────┐
│  Aliyun ASK     │  │   GCP GKE    │  │  Existing K8s Cluster │
│  + RDS MySQL    │  │  + Cloud SQL │  │  (开发环境)           │
│  + Aliyun ES    │  │  + (ES TBD)  │  │                       │
└─────────────────┘  └──────────────┘  └──────────────────────┘
         │                    │                    │
         └────────────────────┴────────────────────┘
                              │
                              ▼
              ┌───────────────────────────────┐
              │   Kubernetes 资源层           │
              │  - ECK Operator              │
              │  - RAGFlow 组件              │
              │  - Gateway/Ingress           │
              └───────────────────────────────┘
```

---

## 2. 架构设计

### 2.1 可行性评估

本方案**完全可行**，且是 **Pulumi 推荐的标准实践**（称为"多层级基础设施管理"）。

**技术优势：**
- ✅ Pulumi 支持在同一程序中管理不同层级资源（L1 基础设施、L2 托管服务、L3 K8s 资源）
- ✅ 自动处理资源依赖关系（如：ASK 创建完成后自动部署 K8s 资源）
- ✅ 声明式状态管理，支持幂等性操作

**架构优势：**
- ✅ 按云厂商分文件实现，符合 Go 模块化开发习惯
- ✅ 便于扩展 GCP、Azure 等其他云平台
- ✅ 开发环境复用同一套 K8s 资源部署逻辑

### 2.2 目录结构

```
pulumi_ragflow/
├── Pulumi.yaml                # Pulumi 项目配置
├── Pulumi.dev.yaml            # 开发环境变量
├── Pulumi.prod-aliyun.yaml    # 阿里云生产环境
├── Pulumi.prod-gcp.yaml       # GCP 生产环境
├── main.go                    # 主入口：逻辑分发 + K8s 资源部署
├── alicloud.go                # 阿里云基础设施实现
├── gcp.go                     # 谷歌云基础设施实现（待实现）
├── types.go                   # 共用数据结构定义
├── utils.go                   # 辅助函数
├── go.mod                     # Go 依赖管理
└── README.md                  # 本文档
```

### 2.3 核心设计原则

1. **多云统一接口**：使用 `CloudProvider` 接口抽象不同云厂商
2. **显式 Provider**：每个云使用独立的 Provider 实例，避免环境变量冲突
3. **配置驱动**：所有参数通过 Pulumi Config 配置，不在代码中硬编码
4. **安全优先**：敏感信息（密码、密钥）使用 Pulumi Secrets 管理

---

## 3. 配置管理

### 3.1 Pulumi.yaml (项目配置)

```yaml
name: ragflow-infrastructure
runtime: go
description: RAGFlow 多云基础设施部署
```

### 3.2 Pulumi.dev.yaml (开发环境)

```yaml
# 使用已有的自管理 K8s 集群
config:
  pulumi:project:
    # 云提供商: "alicloud" | "gcp" | "existing"
    cloud: "existing"

    # Kubernetes 配置 (existing 模式)
    existing_kubeconfig: "~/.kube/config"
    existing_context: "my-cluster"

    # 外部服务配置
    external_mysql: false
    external_es: false

    # RAGFlow 应用配置
    ragflow:
      namespace: "ragflow"
      replicas: 1
      image: "infiniflow/ragflow:dev"
```

### 3.3 Pulumi.prod-aliyun.yaml (阿里云生产环境)

```yaml
config:
  pulumi:project:
    cloud: "alicloud"
    region: "cn-shanghai"

    # 基础设施配置
    external_mysql: true
    external_es: true

    # VPC 配置
    vpc:
      cidr: "10.0.0.0/16"

    # VSwitch 配置
    vswitch:
      cidrs:
        - "10.0.1.0/24"
        - "10.0.2.0/24"

    # MySQL RDS 配置
    mysql:
      engine: "mysql8.0"
      instance_class: "rds.mysql.s3.large"  # 2核8GB
      storage: 100  # GB

    # Elasticsearch 配置
    elasticsearch:
      version: "7.10_with_X-Pack"
      node_count: 3
      node_spec: "elasticsearch.sn1ne.large"  # 4核16GB
      disk_size: 200  # GB
      disk_type: "cloud_essd"

    # ASK 集群配置
    kubernetes:
      version: "1.28.3-aliyun.1"
      service_cidr: "172.21.0.0/20"

    # RAGFlow 应用配置
    ragflow:
      namespace: "ragflow"
      replicas: 3
      image: "infiniflow/ragflow:latest"
```

### 3.4 环境变量

#### 阿里云认证

```bash
# 设置阿里云认证信息
export ALICLOUD_ACCESS_KEY_ID="<your-access-key-id>"
export ALICLOUD_ACCESS_KEY_SECRET="<your-access-key-secret>"
export ALICLOUD_REGION="cn-shanghai"

# 状态后端加密密码
export PULUMI_CONFIG_PASSPHRASE="<your-encryption-passphrase>"
```

> **安全提示：**
> - 请勿将 Access Key 写入代码或提交到版本控制系统
> - 生产环境建议使用 RAM 角色（Role）而非长期密钥
> - 开发环境可使用环境变量或 `~/.pulumi/config.json` 文件

#### GCP 认证（待实现）

```bash
# 方法1: 使用服务账号密钥文件
export GOOGLE_CREDENTIALS="$(cat /path/to/service-account-key.json)"
export GOOGLE_REGION="us-central1"
export GOOGLE_ZONE="us-central1-a"

# 方法2: 使用 gcloud CLI
gcloud auth application-default login
```

---

## 4. 数据结构定义

### types.go

```go
package main

import (
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
)

// CloudProvider 接口：抽象不同云厂商的基础设施部署
type CloudProvider interface {
	// DeployInfra 部署云基础设施
	DeployInfra(ctx *pulumi.Context) (*InfraResult, error)

	// GetRegion 获取部署区域
	GetRegion() string

	// ValidateConfig 验证配置是否完整
	ValidateConfig() error
}

// InfraResult 基础设施部署结果
type InfraResult struct {
	// Kubernetes 集群配置
	Kubeconfig      pulumi.StringOutput
	ClusterName     pulumi.StringOutput
	ClusterEndpoint pulumi.StringOutput

	// MySQL 配置
	MySqlEndpoint   pulumi.StringOutput
	MySqlPort       pulumi.IntOutput
	MySqlDatabase   pulumi.StringOutput
	MySqlUsername   pulumi.StringOutput
	MySqlPassword   pulumi.StringOutput

	// Elasticsearch 配置
	ESEndpoint      pulumi.StringOutput
	ESPort          pulumi.IntOutput
	ESUsername      pulumi.StringOutput
	ESPassword      pulumi.StringOutput

	// 网络配置
	VPCID           pulumi.StringOutput
	VSwitchIDs      pulumi.StringArrayOutput
}
```

---

## 5. 阿里云实现 (alicloud.go)

### 5.1 核心结构

```go
package main

import (
	"fmt"

	"github.com/pulumi/pulumi-alicloud/sdk/v3/go/alicloud"
	"github.com/pulumi/pulumi-alicloud/sdk/v3/go/alicloud/cs"
	"github.com/pulumi/pulumi-alicloud/sdk/v3/go/alicloud/rds"
	"github.com/pulumi/pulumi-alicloud/sdk/v3/go/alicloud/elasticsearch"
	"github.com/pulumi/pulumi-alicloud/sdk/v3/go/alicloud/vpc"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi/config"
)

// AliyunProvider 阿里云基础设施实现
type AliyunProvider struct {
	cfg     *config.Config
	aliCfg  *alicloud.Provider
}

// NewAliyunProvider 创建阿里云 Provider
func NewAliyunProvider(ctx *pulumi.Context, cfg *config.Config) (*AliyunProvider, error) {
	region := cfg.Require("region")

	// 创建显式 Provider
	aliCfg, err := alicloud.NewProvider(ctx, "aliyun", &alicloud.ProviderArgs{
		Region: pulumi.String(region),
	})
	if err != nil {
		return nil, err
	}

	return &AliyunProvider{
		cfg:    cfg,
		aliCfg: aliCfg,
	}, nil
}

// DeployInfra 部署阿里云基础设施
func (p *AliyunProvider) DeployInfra(ctx *pulumi.Context) (*InfraResult, error) {
	result := &InfraResult{}

	// 1. 创建 VPC 和 VSwitch
	network, vswitch, err := p.createNetwork(ctx)
	if err != nil {
		return nil, fmt.Errorf("创建网络失败: %w", err)
	}
	result.VPCID = network.ID()
	result.VSwitchIDs = pulumi.StringArrayOutput(vswitch.ID())

	// 2. 创建 ASK 集群
	cluster, err := p.createASKCluster(ctx, vswitch)
	if err != nil {
		return nil, fmt.Errorf("创建 ASK 集群失败: %w", err)
	}
	result.Kubeconfig = cluster.Kubeconfig
	result.ClusterName = cluster.Name
	result.ClusterEndpoint = cluster.Endpoint

	// 3. 创建 MySQL (如果配置了)
	if p.cfg.GetBool("external_mysql") {
		mysqlEndpoint, mysqlPort, mysqlUser, mysqlPass, err := p.createMySQL(ctx, network, vswitch)
		if err != nil {
			return nil, fmt.Errorf("创建 MySQL 失败: %w", err)
		}
		result.MySqlEndpoint = mysqlEndpoint
		result.MySqlPort = mysqlPort
		result.MySqlUsername = mysqlUser
		result.MySqlPassword = mysqlPass
		result.MySqlDatabase = pulumi.String("ragflow")
	}

	// 4. 创建 Elasticsearch (如果配置了)
	if p.cfg.GetBool("external_es") {
		esEndpoint, esPort, esUser, esPass, err := p.createElasticsearch(ctx, vswitch)
		if err != nil {
			return nil, fmt.Errorf("创建 Elasticsearch 失败: %w", err)
		}
		result.ESEndpoint = esEndpoint
		result.ESPort = esPort
		result.ESUsername = esUser
		result.ESPassword = esPass
	}

	return result, nil
}
```

### 5.2 创建网络资源

```go
// createNetwork 创建 VPC 和 VSwitch
func (p *AliyunProvider) createNetwork(ctx *pulumi.Context) (*vpc.Network, *vpc.Switch, error) {
	cidr := p.cfg.Get("vpc.cidr")
	if cidr == "" {
		cidr = "10.0.0.0/16" // 默认 CIDR
	}

	// 创建 VPC
	network, err := vpc.NewNetwork(ctx, "ragflow-vpc", &vpc.NetworkArgs{
		CidrBlock: pulumi.String(cidr),
	}, pulumi.Provider(p.aliCfg))
	if err != nil {
		return nil, nil, err
	}

	// 创建 VSwitch
	vswitch, err := vpc.NewSwitch(ctx, "ragflow-vswitch", &vpc.SwitchArgs{
		VpcId:     network.ID(),
		CidrBlock: pulumi.String("10.0.1.0/24"),
		ZoneId:    pulumi.String(p.aliCfg.Region + "a"), // 使用区域的第一个可用区
	}, pulumi.Provider(p.aliCfg))
	if err != nil {
		return nil, nil, err
	}

	return network, vswitch, nil
}
```

### 5.3 创建 ASK 集群

```go
// createASKCluster 创建 ASK (ACK Serverless) 集群
func (p *AliyunProvider) createASKCluster(ctx *pulumi.Context, vswitch *vpc.Switch) (*cs.ServerlessKubernetesCluster, error) {
	version := p.cfg.Get("kubernetes.version")
	if version == "" {
		version = "1.28.3-aliyun.1" // 默认版本
	}
	serviceCidr := p.cfg.Get("kubernetes.service_cidr")
	if serviceCidr == "" {
		serviceCidr = "172.21.0.0/20" // 默认 Service CIDR
	}

	// 创建 ASK 集群
	cluster, err := cs.NewServerlessKubernetesCluster(ctx, "ragflow-ask", &cs.ServerlessKubernetesClusterArgs{
		VpcId:       vswitch.VpcId,
		VswitchIds:  pulumi.StringArray{vswitch.ID()},
		Version:     pulumi.String(version),
		ServiceCidr: pulumi.String(serviceCidr),
		ZoneId:      pulumi.String(p.cfg.Require("region") + "a"),
		EnablePublic: pulumi.Bool(false), // 私网访问
	}, pulumi.Provider(p.aliCfg))
	if err != nil {
		return nil, err
	}

	return cluster, nil
}
```

### 5.4 创建 MySQL

```go
// createMySQL 创建 RDS MySQL 实例
func (p *AliyunProvider) createMySQL(ctx *pulumi.Context, network *vpc.Network, vswitch *vpc.Switch) (
	pulumi.StringOutput, pulumi.IntOutput, pulumi.StringOutput, pulumi.StringOutput, error) {

	// 获取配置
	instanceClass := p.cfg.Get("mysql.node_spec")
	if instanceClass == "" {
		instanceClass = "rds.mysql.s3.large" // 默认 2核8GB
	}
	storage := p.cfg.GetInt("mysql.disk_size")
	if storage == 0 {
		storage = 100 // 默认 100GB
	}
	engine := p.cfg.Get("mysql.engine")
	if engine == "" {
		engine = "mysql8.0"
	}

	// 生成随机密码 (生产环境应使用 Pulumi Secrets)
	password := pulumi.Sprintf("Ragflow@%d", pulumi.RandomInt(100000, 999999))

	// 创建 RDS 实例
	instance, err := rds.NewInstance(ctx, "ragflow-mysql", &rds.InstanceArgs{
		Engine:             pulumi.String(engine),
		EngineVersion:      pulumi.String("8.0"),
		InstanceType:       pulumi.String(instanceClass),
		InstanceStorage:    pulumi.Int(storage),
		InstanceChargeType: pulumi.String("Postpaid"),
		VswitchId:          vswitch.ID(),
		SecurityIps:        pulumi.StringArray{pulumi.String("0.0.0.0/0")}, // 生产环境应限制
	}, pulumi.Provider(p.aliCfg), pulumi.Protect(true))
	if err != nil {
		return "", "", "", "", err
	}

	// 创建数据库
	database, err := rds.NewDatabase(ctx, "ragflow-db", &rds.DatabaseArgs{
		InstanceId:  instance.ID(),
		Name:        pulumi.String("ragflow"),
		CharacterSet: pulumi.String("utf8mb4"),
	}, pulumi.Provider(p.aliCfg))
	if err != nil {
		return "", "", "", "", err
	}

	// 创建账户
	account, err := rds.NewAccount(ctx, "ragflow-user", &rds.AccountArgs{
		InstanceId: instance.ID(),
		Name:       pulumi.String("ragflow"),
		Password:   password,
		AccountPrivilege: pulumi.String("ReadWrite"),
		DatabasePrivileges: rds.AccountDatabasePrivilegeArray{
			&rds.AccountDatabasePrivilegeArgs{
				DatabaseName: database.Name,
				Privilege:    pulumi.String("ReadWrite"),
			},
		},
	}, pulumi.Provider(p.aliCfg))
	if err != nil {
		return "", "", "", "", err
	}

	return instance.ConnectionString, instance.Port, account.Name, password, nil
}
```

### 5.5 创建 Elasticsearch

```go
// createElasticsearch 创建阿里云 Elasticsearch 实例
func (p *AliyunProvider) createElasticsearch(ctx *pulumi.Context, vswitch *vpc.Switch) (
	pulumi.StringOutput, pulumi.IntOutput, pulumi.StringOutput, pulumi.StringOutput, error) {

	// 获取配置
	nodeCount := p.cfg.GetInt32("elasticsearch.node_count")
	if nodeCount == 0 {
		nodeCount = 3 // 默认 3 节点
	}
	nodeSpec := p.cfg.Get("elasticsearch.node_spec")
	if nodeSpec == "" {
		nodeSpec = "elasticsearch.sn1ne.large" // 默认 4核16GB
	}
	diskSize := p.cfg.GetInt("elasticsearch.disk_size")
	if diskSize == 0 {
		diskSize = 200 // 默认 200GB
	}
	version := p.cfg.Get("elasticsearch.version")
	if version == "" {
		version = "7.10_with_X-Pack"
	}

	// 生成随机密码
	password := pulumi.Sprintf("ES@%d", pulumi.RandomInt(100000, 999999))

	// 创建 ES 实例
	instance, err := elasticsearch.NewInstance(ctx, "ragflow-es", &elasticsearch.InstanceArgs{
		Description: pulumi.String("RAGFlow Elasticsearch Cluster"),
		VswitchId:   vswitch.ID(),
		Version:     pulumi.String(version),
		NodeCount:   pulumi.Int(nodeCount),
		NodeSpec:    pulumi.String(nodeSpec),
		DiskType:    pulumi.String("cloud_essd"),
		DiskSize:    pulumi.Int(diskSize),
		Password:    password,
		PublicIp:    pulumi.Bool(false), // 私网访问
		KibanaPrivate: pulumi.Bool(true),
	}, pulumi.Provider(p.aliCfg), pulumi.Protect(true))
	if err != nil {
		return "", "", "", "", err
	}

	return instance.Domain, instance.Port, pulumi.String("elastic"), password, nil
}

// GetRegion 获取部署区域
func (p *AliyunProvider) GetRegion() string {
	return p.cfg.Require("region")
}

// ValidateConfig 验证配置
func (p *AliyunProvider) ValidateConfig() error {
	region := p.cfg.Get("region")
	if region == "" {
		return fmt.Errorf("缺少必需配置: region")
	}
	return nil
}
```

---

## 6. 主入口实现 (main.go)

### 6.1 主函数

```go
package main

import (
	"fmt"
	"os"

	"github.com/pulumi/pulumi-kubernetes/sdk/v3/go/kubernetes"
	"github.com/pulumi/pulumi-kubernetes/sdk/v3/go/kubernetes/yaml"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi/config"
)

func main() {
	pulumi.Run(func(ctx *pulumi.Context) error {
		cfg := config.New(ctx, "")

		// 获取云提供商配置
		cloudProvider := cfg.Get("cloud")
		if cloudProvider == "" {
			cloudProvider = "existing" // 默认使用已有集群
		}

		var infra *InfraResult
		var err error
		var k8sProvider *kubernetes.Provider

		// 根据配置选择云提供商
		switch cloudProvider {
		case "alicloud":
			provider, err := NewAliyunProvider(ctx, cfg)
			if err != nil {
				return fmt.Errorf("创建阿里云 Provider 失败: %w", err)
			}
			if err := provider.ValidateConfig(); err != nil {
				return fmt.Errorf("阿里云配置验证失败: %w", err)
			}
			infra, err = provider.DeployInfra(ctx)
			if err != nil {
				return fmt.Errorf("部署阿里云基础设施失败: %w", err)
			}

			// 创建 Kubernetes Provider (使用动态创建的集群)
			k8sProvider, err = kubernetes.NewProvider(ctx, "k8s-provider", &kubernetes.ProviderArgs{
				Kubeconfig: infra.Kubeconfig,
			})
			if err != nil {
				return fmt.Errorf("创建 K8s Provider 失败: %w", err)
			}

		case "gcp":
			// TODO: 实现 GCP Provider
			return fmt.Errorf("GCP Provider 尚未实现")

		case "existing":
			// 使用已有集群，直接读取 kubeconfig
			kubeconfigPath := cfg.Get("existing_kubeconfig")
			if kubeconfigPath == "" {
				kubeconfigPath = os.Getenv("KUBECONFIG")
				if kubeconfigPath == "" {
					kubeconfigPath = os.Getenv("HOME") + "/.kube/config"
				}
			}
			kubeconfigData, err := os.ReadFile(kubeconfigPath)
			if err != nil {
				return fmt.Errorf("读取 kubeconfig 失败: %w", err)
			}

			k8sProvider, err = kubernetes.NewProvider(ctx, "k8s-provider", &kubernetes.ProviderArgs{
				Kubeconfig: pulumi.String(string(kubeconfigData)),
				Context:    pulumi.String(cfg.Get("existing_context")),
			})
			if err != nil {
				return fmt.Errorf("创建 K8s Provider 失败: %w", err)
			}

		default:
			return fmt.Errorf("不支持的云提供商: %s", cloudProvider)
		}

		// 部署 ECK Operator
		if err := deployECK(ctx, k8sProvider); err != nil {
			return fmt.Errorf("部署 ECK 失败: %w", err)
		}

		// 部署 RAGFlow 组件
		if err := deployRAGFlow(ctx, k8sProvider, infra); err != nil {
			return fmt.Errorf("部署 RAGFlow 失败: %w", err)
		}

		// 导出重要信息
		if infra != nil {
			ctx.Export("cluster_endpoint", infra.ClusterEndpoint)
			ctx.Export("mysql_endpoint", infra.MySqlEndpoint)
			ctx.Export("es_endpoint", infra.ESEndpoint)
		}

		return nil
	})
}
```

### 6.2 部署 ECK

```go
// deployECK 部署 ECK Operator
func deployECK(ctx *pulumi.Context, k8sProvider *kubernetes.Provider) error {
	// 1. 部署 ECK CRDs
	_, err := yaml.NewConfigFile(ctx, "eck-crds", &yaml.ConfigFileArgs{
		File: "https://download.elastic.co/downloads/eck/2.11.1/crds.yaml",
	}, pulumi.Provider(k8sProvider))
	if err != nil {
		return err
	}

	// 2. 部署 ECK Operator
	_, err = yaml.NewConfigFile(ctx, "eck-operator", &yaml.ConfigFileArgs{
		File: "https://download.elastic.co/downloads/eck/2.11.1/operator.yaml",
	}, pulumi.Provider(k8sProvider))

	return err
}
```

### 6.3 部署 RAGFlow

```go
// deployRAGFlow 部署 RAGFlow 应用
func deployRAGFlow(ctx *pulumi.Context, k8sProvider *kubernetes.Provider, infra *InfraResult) error {
	// TODO: 调用现有的部署逻辑
	// 这里应该包含:
	// - 创建 Namespace
	// - 部署 Deployment/StatefulSet
	// - 创建 Service
	// - 创建 Gateway/Ingress
	// - 创建 Secret (数据库密码等)

	// 示例: 创建数据库 Secret
	if infra != nil && infra.MySqlPassword != "" {
		_, err := createDatabaseSecret(ctx, k8sProvider, infra)
		if err != nil {
			return err
		}
	}

	return nil
}

// createDatabaseSecret 创建包含数据库凭证的 Secret
func createDatabaseSecret(ctx *pulumi.Context, k8sProvider *kubernetes.Provider, infra *InfraResult) error {
	_, err := corev1.NewSecret(ctx, "ragflow-db-credentials", &corev1.SecretArgs{
		Metadata: &metav1.ObjectMetaArgs{
			Name:      pulumi.String("ragflow-db-credentials"),
			Namespace: pulumi.String("ragflow"),
		},
		StringData: pulumi.StringMap{
			"mysql-host":     infra.MySqlEndpoint,
			"mysql-port":     pulumi.Sprintf("%d", infra.MySqlPort),
			"mysql-database": infra.MySqlDatabase,
			"mysql-user":     infra.MySqlUsername,
			"mysql-password": infra.MySqlPassword,
			"es-host":        infra.ESEndpoint,
			"es-port":        pulumi.Sprintf("%d", infra.ESPort),
			"es-user":        infra.ESUsername,
			"es-password":    infra.ESPassword,
		},
	}, pulumi.Provider(k8sProvider))

	return err
}
```

---

## 7. 环境准备与安装

### 7.1 Pulumi CLI

```bash
# 安装 Pulumi CLI
curl -fsSL https://get.pulumi.com | sh

# 验证安装
pulumi version
```

### 7.2 Go 依赖

```bash
# 进入项目目录
cd pulumi_ragflow

# 安装 Go 依赖
go mod download

# 安装 Pulumi Providers
pulumi plugin install resource kubernetes v4.24.1
pulumi plugin install resource alicloud v3.30.0
pulumi plugin install resource gcp v6.36.0
```

### 7.3 RAM 权限策略

确保使用的 AccessKey 拥有以下权限：

| 权限策略 | 用途 |
|---------|------|
| `AliyunVPCFullAccess` | 创建和管理 VPC、VSwitch |
| `AliyunCSFullAccess` | 创建和管理 ASK/ACK 集群 |
| `AliyunRDSFullAccess` | 创建和管理 RDS MySQL 实例 |
| `AliyunElasticsearchFullAccess` | 创建和管理 ES 集群 |
| `AliyunRAMFullAccess` | 自动创建服务关联角色 |

### 7.4 服务开通检查

在公有云环境下，请确保以下服务已开通：

1. **容器服务** (ACK/ASK)
2. **访问控制** (RAM)
3. **资源编排** (ROS) - 某些底层 API 需要服务关联角色
4. **云数据库** (RDS)
5. **Elasticsearch**

---

## 8. 部署流程

### 8.1 开发环境部署 (使用已有 K8s)

```bash
# 1. 设置环境变量
export KUBECONFIG="$HOME/.kube/config"
export PULUMI_CONFIG_PASSPHRASE="dev-passphrase"

# 2. 初始化 Stack
pulumi stack init dev

# 3. 设置配置文件
cp Pulumi.dev.yaml Pulumi.stack.yaml

# 4. 预览部署
pulumi preview

# 5. 执行部署
pulumi up
```

### 8.2 阿里云生产环境部署

```bash
# 1. 设置阿里云认证
export ALICLOUD_ACCESS_KEY_ID="<your-access-key-id>"
export ALICLOUD_ACCESS_KEY_SECRET="<your-access-key-secret>"
export ALICLOUD_REGION="cn-shanghai"
export PULUMI_CONFIG_PASSPHRASE="prod-passphrase"

# 2. 登录状态后端 (可选，使用 OSS)
pulumi login oss://my-pulumi-state

# 3. 初始化 Stack
pulumi stack init prod-aliyun

# 4. 设置配置文件
cp Pulumi.prod-aliyun.yaml Pulumi.stack.yaml

# 5. 预览部署
pulumi preview

# 6. 执行部署
pulumi up

# 7. 获取输出信息
pulumi stack output
```

### 8.3 资源清理

```bash
# 销毁所有资源
pulumi destroy

# 删除 Stack
pulumi stack rm dev
```

---

## 9. 最佳实践与注意事项

### 9.1 安全最佳实践

1. **Secrets 管理**
   - 使用 `pulumi.Secret` 包装敏感信息
   - 生产环境使用 OSS 加密存储状态文件
   - 定期轮换数据库密码

2. **权限控制**
   - 遵循最小权限原则
   - 使用 RAM 角色替代长期密钥
   - 定期审计 AccessKey 使用情况

3. **网络安全**
   - MySQL 和 ES 仅允许私网访问
   - 配置安全组限制 IP 白名单
   - 启用 VPC 内的端点私网连接

### 9.2 成本优化

1. **开发环境**
   - 使用最小实例规格
   - 部署单副本应用
   - 不使用外部数据库，使用 K8s 内部部署

2. **生产环境**
   - 根据实际负载选择实例规格
   - 启用 RDS 和 ES 的实例保护 (`p.Protect(true)`)
   - 监控资源使用情况，及时调整

### 9.3 高可用性

1. **多可用区部署**
   - VSwitch 分布在不同可用区
   - MySQL 主备跨可用区部署
   - ES 节点分布在不同可用区

2. **备份策略**
   - RDS 自动备份开启
   - ES 快照定期备份
   - Pulumi 状态文件定期备份

### 9.4 故障排查

1. **资源创建失败**
   ```bash
   # 查看详细日志
   pulumi up --verbose 3

   # 查看资源状态
   pulumi stack output
   ```

2. **权限问题**
   - 检查 RAM 用户权限
   - 确认服务关联角色已创建

3. **网络连接问题**
   - 检查 VPC 和 VSwitch 配置
   - 确认安全组规则正确
   - 验证 DNS 解析

---

## 10. 下一步工作

### 10.1 阿里云实现优先级

- [ ] P1: 实现 `alicloud.go` 基础功能
- [ ] P1: 实现 `main.go` 编排逻辑
- [ ] P1: 集成现有 K8s 资源部署代码
- [ ] P2: 完善 Secret 管理和敏感信息加密
- [ ] P2: 添加多可用区支持
- [ ] P3: 实现自动备份和恢复

### 10.2 GCP 实现

- [ ] P1: 实现 `gcp.go` 基础框架
- [ ] P1: 实现 GKE 集群创建
- [ ] P2: 实现 Cloud SQL 创建
- [ ] P3: 实现 ES 或替代方案

### 10.3 测试与文档

- [ ] 编写单元测试
- [ ] 编写集成测试
- [ ] 完善用户文档
- [ ] 创建故障排查指南

---

## 11. 附录

### 11.1 参考文档

- [Pulumi 阿里云 Provider](https://www.pulumi.com/registry/packages/alicloud/)
- [Pulumi Kubernetes Provider](https://www.pulumi.com/registry/packages/kubernetes/)
- [阿里云 ACK Serverless 文档](https://help.aliyun.com/product/150368.html)
- [阿里云 RDS 文档](https://help.aliyun.com/product/26090.html)
- [阿里云 Elasticsearch 文档](https://help.aliyun.com/product/129409.html)

### 11.2 版本历史

| 版本 | 日期 | 变更说明 |
|------|------|---------|
| 0.1 | 2026-01-28 | 初始版本，定义架构和数据结构 |

### 11.3 贡献指南

如需修改此规格文档，请：

1. 保持结构清晰，使用标准 Markdown 格式
2. 代码示例使用语法高亮
3. 更新版本历史和变更说明
4. 提交前进行代码审查

---

**文档维护者**: RAGFlow 基础设施团队
**最后更新**: 2026-01-28
