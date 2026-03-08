# Pulumi Custom Provider for Aliyun Managed Kubernetes

## Document Information

- **Title**: Custom Pulumi Provider for Aliyun Managed Kubernetes Cluster
- **Version**: 1.0
- **Date**: 2025-01-29
- **Status**: Draft
- **Author**: AI Assistant
- **Reviewers**: Pending

---

## 1. Background and Problem Statement

### 1.1 Current Situation

Pulumi alicloud provider (`cs.Kubernetes`) only supports creating **dedicated Kubernetes clusters** (ACK专有集群), which requires:
- `MasterInstanceTypes` parameter (mandatory)
- `MasterDiskCategory` parameter (mandatory)
- `MasterDiskSize` parameter (mandatory)

### 1.2 The Problem

**Quota Limitation**: The Aliyun account has a quota of **0** for dedicated clusters (`q_Kubernetes_Cluster`), but a quota of **100** for managed Pro clusters (`ACK托管集群Pro版总数`).

**Root Cause**: Pulumi alicloud provider's `cs.Kubernetes` resource corresponds to Aliyun ROS resource type `ALIYUN::CS::Kubernetes` (dedicated cluster), NOT `ALIYUN::CS::ManagedKubernetesCluster` (managed cluster).

### 1.3 Desired State

Ability to create Aliyun **Managed Kubernetes Pro clusters** (托管集群Pro版) using Pulumi with full infrastructure-as-code capabilities, including:
- Cluster creation with proper quota (100 available)
- Integration with Kubernetes provider for resource deployment
- Seamless IaC experience

---

## 2. Solution Overview

### 2.1 Proposed Solution

Create a **custom Pulumi provider** that uses Aliyun Go SDK to create managed Kubernetes clusters via Aliyun APIs:
- **ACK Managed Pro Clusters** (托管集群Pro版) - quota: 100
- **ASK Serverless Clusters** (ACK Serverless) - quota: 3

### 2.2 Key Features

1. **ManagedKubernetesCluster Resource**
   - Custom Pulumi resource type
   - Uses Aliyun SDK under the hood
   - Supports both ACK Pro and ASK clusters
   - Outputs cluster credentials for Kubernetes provider integration

2. **Cluster Type Support**
   - **ACK Pro**: `ClusterType = "ManagedKubernetes"`, `ClusterSpec = "ack.pro.small"`
   - **ASK**: `ClusterType = "ManagedKubernetes"` + `Profile = "Serverless"` + `ClusterSpec = "ack.standard"`
   - Both types have sufficient quota (100 for ACK Pro, 3 for ASK)

3. **Full IaC Integration**
   - Works with existing Pulumi resources (VPC, VSwitch, etc.)
   - Outputs kubeconfig for Kubernetes provider
   - Supports standard Pulumi operations (create, update, delete, import)

4. **Compatibility**
   - Compatible with existing Kubernetes provider
   - No changes needed to k8s resource deployment code
   - Maintains consistent Pulumi workflow

### 2.3 Success Criteria

- ✅ Can create ACK Managed Pro clusters (配额100)
- ✅ Can create ASK Serverless clusters (配额3)
- ✅ Outputs cluster credentials (endpoint, kubeconfig)
- ✅ Integrates with Kubernetes provider for resource deployment
- ✅ Full Pulumi lifecycle support (create, update, delete)
- ✅ Type-safe Go implementation
- ✅ Production-ready code quality

### 2.4 Cluster Type Comparison

| Feature | ACK托管集群Pro版 | ASK (ACK Serverless集群) |
|---------|-----------------|-------------------|
| Aliyun Resource Type | `ALIYUN::CS::ManagedKubernetesCluster` | `ALIYUN::CS::ManagedKubernetesCluster` (profile:Serverless) |
| Cluster Type Value | `ManagedKubernetes` | `Serverless` |
| Cluster Spec | `ack.pro.small` | `ack.standard.small` |
| Quota | 100 | 3 |
| Master Nodes | Managed by Aliyun (3 nodes, HA) | Managed by Aliyun (serverless) |
| Worker Nodes | User-configured via NodePools | None (serverless) |
| Pod CIDR | Required | Not required |
| VSwitch Requirement | At least 1 VSwitch | At least 1 VSwitch |
| Use Case | Production workloads | Dev/test, variable workloads |
| Cost Model | Pay for worker nodes | Pay per pod execution time |

---

## 3. Technical Architecture

### 3.1 High-Level Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     Pulumi Program                         │
├─────────────────────────────────────────────────────────────┤
│                                                              │
│  ┌──────────────────────────────────────────────────────┐   │
│  │ Custom Provider: ManagedKubernetesCluster            │   │
│  │  - Implements pulumi.Resource                       │   │
│  │  - Uses Aliyun Go SDK                               │   │
│  │  - Calls: cs.CreateManagedCluster()                 │   │
│  │  - Outputs: clusterID, endpoint, kubeconfig         │   │
│  └──────────────────────────────────────────────────────┘   │
│                          ↓                                   │
│  ┌──────────────────────────────────────────────────────┐   │
│  │ Kubernetes Provider                                  │   │
│  │  - Uses kubeconfig from custom provider            │   │
│  │  - Creates: Deployment, Service, Ingress, etc.      │   │
│  └──────────────────────────────────────────────────────┘   │
│                                                              │
└─────────────────────────────────────────────────────────────┘
                              ↓
                    ┌─────────────────────┐
                    │  Aliyun API         │
                    │  - CreateManagedK8s │
                    │  - DescribeCluster  │
                    │  - GetKubeconfig     │
                    └─────────────────────┘
```

### 3.2 Resource Definition

#### ManagedKubernetesCluster Resource

```go
type ManagedKubernetesCluster struct {
    pulumi.ResourceState

    // Input properties
    Name         pulumi.StringInput
    VpcID        pulumi.StringInput
    VSwitchIDs   pulumi.StringArrayInput
    ClusterType  pulumi.StringInput    // "ManagedKubernetes" (both ACK Pro and ASK)
    ClusterSpec  pulumi.StringInput    // "ack.pro.small" (ACK Pro) or "ack.standard" (ASK)
    Profile      pulumi.StringInput    // "Default" (ACK Pro) or "Serverless" (ASK)
    Version      pulumi.StringInput    // e.g., "1.34.3-aliyun.1"
    ServiceCidr  pulumi.StringPtrInput
    PodCidr      pulumi.StringPtrInput // Required for ACK Pro, not used for ASK
    LoginPassword pulumi.StringInput   // Required for ACK Pro, not used for ASK
    Addons       ManagedKubernetesClusterAddonArrayInput

    // Output properties
    ClusterID    pulumi.StringOutput
    ClusterName  pulumi.StringOutput
    ClusterType  pulumi.StringOutput
    Endpoint     pulumi.StringOutput   // Private API server endpoint
    Kubeconfig   pulumi.StringOutput   // Generated kubeconfig
    TaskID       pulumi.StringOutput   // Creation task ID
}
```

**Important Notes**:
- **Profile**: Determines whether to create ACK Pro or ASK
  - `"Default"` (or omit) → ACK托管集群Pro版
  - `"Serverless"` → ACK Serverless集群 (ASK)
- **ClusterType**: Always `"ManagedKubernetes"` for both ACK Pro and ASK
- **ClusterSpec**: Fine-tunes the cluster variant
  - For ACK Pro: `"ack.pro.small"` (Pro托管集群)
  - For ASK: `"ack.standard"` (标准Serverless)
- **PodCidr**: Required for ACK Pro, not used for ASK
- **LoginPassword**: Required for ACK Pro (worker nodes), not used for ASK

### 3.3 API Calls

#### For ACK托管集群Pro版 (ManagedKubernetes)

1. **Create Cluster**
   ```
   POST /clusters
   {
     "name": "ragflow-k8s",
     "cluster_type": "ManagedKubernetes",
     "cluster_spec": "ack.pro.small",
     "vpcid": "${vpc_id}",
     "vswitch_ids": ["${vswitch_ids}"],
     "service_cidr": "172.21.0.0/20",
     "pod_cidr": "10.1.0.0/16",
     "login_password": "${password}",
     // ...
   }
   ```

#### For ASK (ACK Serverless集群)

1. **Create Cluster**
   ```
   POST /clusters
   {
     "name": "ragflow-acs",
     "cluster_type": "Serverless",
     "cluster_spec": "ack.standard.small",
     "vpcid": "${vpc_id}",
     "vswitch_ids": ["${vswitch_ids}"],
     "service_cidr": "172.21.0.0/20",
     // Note: No pod_cidr, no login_password required
   }
   ```

#### Common Operations (Both Types)

2. **Wait for Cluster Ready**
   ```
   GET /tasks/{taskId}
   Poll until state = "OK"
   ```

3. **Get Cluster Credentials**
   ```
   GET /kubernetes_clusters/{clusterId}/user_kubeconfig
   OR
   GET /clusters/{clusterId}/user_kubeconfig
   Returns: kubeconfig content
   ```

### 3.4 Integration Points

| Component | Integration Method | Data Flow |
|-----------|-------------------|-----------|
| VPC/VSwitch | Pulumi resource references | `vpc.ID()`, `vswitch.ID()` |
| Kubernetes Provider | Kubeconfig output | `cluster.Kubeconfig` |
| K8s Resources | Provider injection | `pulumi.Provider(k8sProvider)` |

---

## 4. Implementation Plan

### 4.1 File Structure

```
pulumi_ragflow/
├── aliyun.go                          # Existing code
├── aliyun_managed_k8s.go              # NEW: Custom provider
├── aliyun_managed_k8s_test.go         # NEW: Unit tests
├── main.go                            # Existing code
├── go.mod                             # Add Aliyun SDK dependency
└── Pulumi.ali.yaml                    # No changes needed
```

### 4.2 Dependencies

Add to `go.mod`:
```go
require (
    github.com/aliyun/alibaba-cloud-sdk-go v1.62.703
    github.com/aliyun/alibaba-cloud-sdk-go/services/cs v1.62.703
)
```

### 4.3 Development Phases

**Implementation Decisions:**
- **Scope**: Focus on ACK托管集群Pro版 only (ClusterType="ManagedKubernetes", ClusterSpec="ack.pro.small")
- **Testing**: Integration tests with real cluster creation
- **Kubeconfig**: Automatic retrieval during Create operation (poll task → describe cluster → get kubeconfig)
- **Workflow**: Work directly on `puluimi_beyond_k8s` branch

#### Phase 1: Core Provider (1-2 days)
- [ ] Implement `ManagedKubernetesCluster` resource struct (ACK Pro only)
- [ ] Implement `Create()` method with Aliyun SDK integration
  - [ ] Call `CreateCluster` API
  - [ ] Poll `DescribeTask` API until completion (10s interval, 30min timeout)
  - [ ] Call `DescribeCluster` API to get cluster details
  - [ ] Call `DescribeClusterUserKubeconfig` API to get kubeconfig
- [ ] Implement `Read()` method for cluster status sync
- [ ] Implement `Delete()` method for cluster cleanup
- [ ] Add error handling and logging

#### Phase 2: Kubeconfig Generation (included in Phase 1)
- [ ] Implement kubeconfig retrieval in Create() method
- [ ] Validate kubeconfig format and connectivity
- [ ] Store kubeconfig in Pulumi state as output

#### Phase 3: Integration (0.5 day)
- [ ] Update `createKubernetesCluster()` in `aliyun.go` to use custom provider
- [ ] Pass kubeconfig output to Kubernetes provider
- [ ] Test end-to-end: VPC → Cluster → K8s resources
- [ ] Update documentation

#### Phase 4: Testing (1 day)
- [ ] Integration test: Create ACK Pro cluster
- [ ] Integration test: Deploy k8s resources using kubeconfig
- [ ] Integration test: Update and delete operations
- [ ] Documentation review

**Total Estimated Time**: 3-4 days

**Future Enhancements (Out of Scope):**
- Unit tests with mocked Aliyun SDK client
- Unit tests with mocked Aliyun SDK client

---

## 5. API Specification

### 5.1 Resource Inputs

| Parameter | Type | Required (ACK Pro) | Required (ASK) | Default | Description |
|-----------|------|-------------------|----------------|---------|-------------|
| `Name` | string | Yes | Yes | - | Cluster name |
| `VpcID` | string | Yes | Yes | - | VPC ID |
| `VSwitchIDs` | []string | Yes | Yes | - | VSwitch IDs (at least 1 for ACK Pro, 2 for ASK) |
| `ClusterType` | string | No | No | `ManagedKubernetes` | Always `ManagedKubernetes` (both ACK Pro and ASK) |
| `ClusterSpec` | string | No | No | `ack.pro.small` | `ack.pro.small` (ACK Pro) or `ack.standard` (ASK) |
| `Profile` | string | No | No | `Default` | `Default` (ACK Pro) or `Serverless` (ASK) |
| `Version` | string | No | No | Latest | Kubernetes version (e.g., "1.34.3-aliyun.1") |
| `ServiceCidr` | string | No | No | "172.21.0.0/20" | Service CIDR |
| `PodCidr` | string | Yes | No | "10.1.0.0/16" | Pod CIDR (required for ACK Pro) |
| `LoginPassword` | string | Yes | No | - | SSH login password (required for ACK Pro worker nodes) |
| `Addons` | []Addon | No | No | - | List of addons (terway, csi, etc.) |

**Cluster Type Selection Guide**:
- **ACK Pro (托管集群Pro版)**: `ClusterType = "ManagedKubernetes"` + `ClusterSpec = "ack.pro.small"`
  - Quota: 100
  - Requires: `PodCidr`, `LoginPassword`
  - Use case: Production workloads

- **ASK (ACK Serverless集群)**: `Profile = "Serverless"` + `ClusterSpec = "ack.standard"`
  - Quota: 3
  - No `PodCidr`, no `LoginPassword` required
  - Use case: Development/testing, variable workloads

### 5.2 Resource Outputs

| Parameter | Type | Description |
|-----------|------|-------------|
| `ClusterID` | string | Aliyun cluster ID |
| `ClusterName` | string | Cluster name |
| `Endpoint` | string | Private API server endpoint |
| `Kubeconfig` | string | Kubeconfig file content |
| `TaskID` | string | Cluster creation task ID |

### 5.3 Usage Example

```go
// Create managed cluster using custom provider
cluster, err := aliyun.NewManagedKubernetesCluster(ctx, "ragflow-k8s",
    &aliyun.ManagedKubernetesClusterArgs{
        Name:        pulumi.String("ragflow-k8s"),
        VpcID:       network.ID(),
        VSwitchIDs:  pulumi.StringArray{vswitch.ID()},
        ClusterSpec: pulumi.String("ack.pro.small"),
        Version:     pulumi.String("1.34.3-aliyun.1"),
        LoginPassword: pulumi.String("MySecurePassword123!"),
    })

// Use kubeconfig with Kubernetes provider
k8sProvider, err := kubernetes.NewProvider(ctx, "k8s",
    &kubernetes.ProviderArgs{
        Kubeconfig: cluster.Kubeconfig,
    })

// Deploy k8s resources
deployment, err := appsv1.NewDeployment(ctx, "ragflow",
    &appsv1.DeploymentArgs{
        // ... deployment spec
    },
    pulumi.Provider(k8sProvider))
```

---

## 6. Configuration Changes

### 6.1 Pulumi.ali.yaml

No changes required. Existing configuration remains compatible:

```yaml
pulumi_ragflow:create_cluster: "true"
pulumi_ragflow:cluster.type: "Managed"  # Will use custom provider
pulumi_ragflow:kubernetes.version: 1.34.3-aliyun.1
```

### 6.2 New Configuration Options (Optional)

```yaml
# Optional: Explicitly choose between custom and default provider
pulumi_ragflow:use_managed_provider: "true"  # Use custom provider

# Optional: Cluster spec (ack.pro.small or ack.standard)
pulumi_ragflow:cluster_spec: "ack.pro.small"  # Default: ack.pro.small
```

---

## 7. Testing Strategy

### 7.1 Unit Tests

```go
func TestManagedKubernetesCluster_Create(t *testing.T) {
    // Mock Aliyun SDK client
    // Test Create() method
    // Verify API calls
    // Check error handling
}

func TestManagedKubernetesCluster_Kubeconfig(t *testing.T) {
    // Test kubeconfig generation
    // Validate format
    // Check credential embedding
}
```

### 7.2 Integration Tests

```bash
# Test 1: Create cluster
pulumi up --target=aliyun:index:ManagedKubernetesCluster:ragflow-k8s

# Test 2: Verify cluster creation
aliyun cs GET /clusters --region cn-shanghai

# Test 3: Test k8s resource deployment
pulumi up

# Test 4: Verify resources
kubectl get deployments -n ragflow

# Test 5: Cleanup
pulumi destroy
```

### 7.3 Test Scenarios

| Scenario | Expected Result |
|----------|----------------|
| Create cluster (Pro) | Success, uses quota 100 |
| Create cluster (Standard) | Success, uses quota 100 |
| Invalid VSwitch IDs | Failure, clear error message |
| Missing password | Validation error |
| Deploy k8s resources | Success, resources created |
| Delete cluster | Success, cluster removed |
| Update cluster config | Success, cluster updated |

---

## 8. Error Handling

### 8.1 Common Errors

| Error | Handling Strategy |
|-------|-------------------|
| Quota exceeded | Clear message: "Managed cluster quota exceeded (100 available)" |
| Invalid VSwitch IDs | Validate before API call |
| Cluster creation timeout | Poll with timeout (30 min) |
| Credential retrieval failed | Retry with backoff |
| Concurrent updates | Pulumi state management |

### 8.2 Error Messages

```go
// Example
if quotaError {
    return fmt.Errorf("failed to create managed cluster: quota exceeded. "+
        "Current: %d/%d, Available: %d. "+
        "Visit: https://quotas.console.aliyun.com/products/csk/quotas",
        used, limit, available)
}
```

---

## 9. Documentation Updates

### 9.1 Files to Update

- [ ] `README.md` - Add managed cluster section
- [ ] `aliyun_managed_k8s.go` - Code documentation
- [ ] `Pulumi.ali.yaml` - Add comments for new options
- [ ] `deploy-k8s-cluster.md` - Create deployment guide

### 9.2 Documentation Sections

1. **Overview**: What is custom provider and why we need it
2. **Configuration**: How to configure and use
3. **Architecture**: Technical details and API calls
4. **Integration**: How it works with Kubernetes provider
5. **Troubleshooting**: Common issues and solutions

---

## 10. Rollback Plan

### 10.1 Rollback Criteria

- ❌ Critical bugs in production
- ❌ Performance issues
- ❌ Security vulnerabilities
- ❌ Integration failures

### 10.2 Rollback Strategy

1. **Revert Code**: Remove custom provider code
2. **Restore Previous Implementation**: Use original `cs.Kubernetes`
3. **Update Documentation**: Remove references to custom provider
4. **Communicate**: Notify team of rollback

### 10.3 Rollback Time

- **Code revert**: 5 minutes
- **Testing**: 10 minutes
- **Documentation**: 5 minutes
- **Total**: ~20 minutes

---

## 11. Risks and Mitigation

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Aliyun SDK API changes | Low | High | Use stable SDK version, version pin |
| Quota issues | Low | Medium | Verify quota before implementation |
| Kubeconfig generation issues | Low | High | Thorough testing, fallback to CLI |
| Pulumi state corruption | Low | High | Regular backups, state verification |
| Performance degradation | Low | Medium | Optimize polling intervals |
| Integration bugs | Medium | Medium | Comprehensive integration tests |

---

## 12. Timeline and Milestones

### Week 1: Implementation
- **Day 1-2**: Core provider implementation (Create, Read, Delete)
- **Day 3**: Kubeconfig generation and output formatting
- **Day 4**: Integration with existing code
- **Day 5**: Testing and bug fixes

### Week 2: Validation
- **Day 1**: Code review and refinements
- **Day 2-3**: Integration testing
- **Day 4**: Documentation updates
- **Day 5**: Production readiness check

### Deliverables

- [ ] Custom provider code
- [ ] Unit tests (passing)
- [ ] Integration tests (passing)
- [ ] Documentation (updated)
- [ ] Example deployment (successful)

---

## 13. Open Questions and Discussion Points

### 13.1 Technical

1. **SDK Version**: Which Aliyun SDK version to use? (Recommend: latest stable)
2. **Polling Strategy**: How often to poll for cluster status? (Recommend: 10s interval, 30min timeout)
3. **Kubeconfig Storage**: Store in state or always regenerate? (Recommend: Regenerate on read)
4. **Password Management**: How to handle login password securely? (Recommend: Config secret)

### 13.2 Process

1. **Code Review**: Who reviews the implementation?
2. **Testing Environment**: Do we have a test environment?
3. **Approval Process**: How to approve for production use?

---

## 14. Sign-Off

| Role | Name | Signature | Date |
|------|------|-----------|------|
| Author | AI Assistant | | 2025-01-29 |
| Reviewer | | | |
| Approver | | | |

---

## Appendix A: References

- [Aliyun CS API Documentation](https://help.aliyun.com/document_detail/86493.html)
- [Aliyun Go SDK](https://github.com/aliyun/alibaba-cloud-sdk-go)
- [Pulumi Custom Provider Guide](https://www.pulumi.com/docs/guides/custom-providers/)
- [ROS ManagedKubernetesCluster Template](https://github.com/aliyun/ros-templates/blob/master/resources/cs/managed-kubernetes-cluster.yml)

---

## Appendix B: Code Examples

### B.1 Minimal Usage

```go
cluster, err := aliyun.NewManagedKubernetesCluster(ctx, "k8s",
    &aliyun.ManagedKubernetesClusterArgs{
        Name:     pulumi.String("my-cluster"),
        VpcID:    vpc.ID(),
        VSwitchIDs: pulumi.StringArray{vswitch.ID()},
        LoginPassword: pulumi.String("SecurePass123!"),
    })
```

### B.2 Full Configuration

```go
cluster, err := aliyun.NewManagedKubernetesCluster(ctx, "k8s",
    &aliyun.ManagedKubernetesClusterArgs{
        Name:        pulumi.String("ragflow-k8s"),
        VpcID:       vpc.ID(),
        VSwitchIDs:  pulumi.StringArray{
            vswitch1.ID(),
            vswitch2.ID(),
            vswitch3.ID(),
        },
        ClusterSpec: pulumi.String("ack.pro.small"),
        Version:     pulumi.String("1.34.3-aliyun.1"),
        ServiceCidr: pulumi.String("172.21.0.0/20"),
        PodCidr:     pulumi.String("10.1.0.0/16"),
        LoginPassword: pulumi.String("SecurePass123!"),
        Addons: aliyun.ManagedKubernetesClusterAddonArray{
            &aliyun.ManagedKubernetesClusterAddonArgs{
                Name: pulumi.String("terway-eniip"),
            },
            &aliyun.ManagedKubernetesClusterAddonArgs{
                Name: pulumi.String("csi-plugin"),
            },
        },
    })
```

### B.3 Kubernetes Provider Integration

```go
// Create cluster
cluster, err := aliyun.NewManagedKubernetesCluster(ctx, "k8s", clusterArgs)

// Create Kubernetes provider
k8sProvider, err := kubernetes.NewProvider(ctx, "k8s",
    &kubernetes.ProviderArgs{
        Kubeconfig: cluster.Kubeconfig,
    })

// Create namespace
ns, err := corev1.NewNamespace(ctx, "ragflow", nil,
    pulumi.Provider(k8sProvider))

// Create deployment
deploy, err := appsv1.NewDeployment(ctx, "ragflow",
    &appsv1.DeploymentArgs{
        Metadata: &metav1.ObjectMetaArgs{
            Namespace: ns.Metadata.Name(),
        },
        Spec: &appsv1.DeploymentSpecArgs{
            // ... deployment configuration
        },
    },
    pulumi.Provider(k8sProvider))
```

---

**END OF SPECIFICATION**
