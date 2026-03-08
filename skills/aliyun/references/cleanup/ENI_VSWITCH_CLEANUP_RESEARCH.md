# Aliyun ASK/ACK Orphaned ENI and vSwitch Deletion Issue

## Problem Summary

When using Pulumi (or Terraform) to manage Aliyun ACK (Serverless Kubernetes) resources, destroying the stack often fails with this error:

```
error: deleting vswitch: [ERROR] Resource vsw-xxx DeleteVSwitch Failed!!!
Code: DependencyViolation.NetworkInterface
Message: The specified resource depends on [NetworkInterface], so the operation cannot be completed.
```

Similarly, security group deletion may fail with:

```
error: deleting security group: [ERROR] Resource sg-xxx DeleteSecurityGroup Failed!!!
Code: DependencyViolation
Message: There is still instance(s) in the specified security group.
```

## Root Cause Analysis

### 1. ASK/ACK Creates Resources Outside Pulumi State

**ACK (Alibaba Cloud Container Service for Kubernetes)** and **ASK (Serverless Kubernetes)** create additional resources that are **NOT tracked** by Pulumi:

- **Elastic Network Interfaces (ENIs)**: Created dynamically for each pod/ECI
- **ECI (Elastic Container Instance)**: Serverless containers that create their own ENIs
- **Load Balancers**: Automatic creation for Services

These resources are created by the Kubernetes cluster itself, not by Pulumi, so they are **not in Pulumi's state file**.

### 2. Cluster Deletion Does Not Clean Up All Resources

According to Alibaba Cloud documentation:

> *"这种情况下节点上可能残留之前集群使用的ENI资源"*
> (In this case, there may be residual ENI resources from the previous cluster on the node)

Source: https://www.alibabacloud.com/help/zh/ack/ack-managed-and-ack-dedicated/user-guide/increase-pod-vswitches-in-a-terway-cluster

### 3. Resource Dependency Chain

The deletion order is critical:

```
VPC → vSwitch → ENI
```

You cannot delete a vSwitch if ENIs are attached to it, and you cannot delete a VPC if vSwitches exist.

## Is This a Bug?

**No, this is NOT a bug** in terraform-provider-alicloud or Pulumi. This is a **design limitation** of how Kubernetes and cloud providers interact:

1. **Kubernetes creates resources dynamically** (ENIs for pods, load balancers for services)
2. **Pulumi only tracks what it creates** (the cluster itself, not the resources the cluster creates)
3. **Cluster deletion doesn't guarantee cleanup** of all dynamically created resources

This is similar to issues in AWS with EKS and EBS volumes, or in Azure with AKS and managed disks.

## Solution: Manual Cleanup Process

### Prerequisites

1. Install Aliyun CLI: https://help.aliyun.com/document_detail/110301.htm
2. Configure credentials: `aliyun configure`
3. Identify the vSwitch IDs that are failing to delete

### Option 1: Use the Automated Script

```bash
# Make the script executable
chmod +x cleanup_orphaned_eni.sh

# Run the script with your vSwitch IDs
./cleanup_orphaned_eni.sh vsw-uf6fs4789l23oga72s6op vsw-uf6mqj5obhfcovtv1cyaz
```

The script will:
1. List all ENIs attached to the specified vSwitches
2. Identify orphaned ENIs (not attached to any ECS instance)
3. Prompt for confirmation
4. Delete the orphaned ENIs

### Option 2: Manual Console Cleanup

1. **Delete the Kubernetes cluster** (if not already deleted):
   ```bash
   pulumi destroy -s <stack-name>
   ```

2. **List orphaned ENIs** using Aliyun CLI:
   ```bash
   aliyun ecs DescribeNetworkInterfaces \
     --RegionId cn-shanghai \
     --VSwitchId vsw-uf6fs4789l23oga72s6op
   ```

3. **Delete orphaned ENIs**:
   ```bash
   aliyun ecs DeleteNetworkInterface \
     --RegionId cn-shanghai \
     --NetworkInterfaceId eni-xxxxxxxx
   ```

4. **Verify ENI deletion**:
   ```bash
   aliyun ecs DescribeNetworkInterfaces \
     --RegionId cn-shanghai \
     --VSwitchId vsw-uf6fs4789l23oga72s6op
   ```

5. **Delete vSwitch**:
   - Go to VPC console: https://vpc.console.aliyun.com/
   - Find the vSwitch
   - Click "Delete"

6. **Delete security group** (if still failing):
   - Go to ECS console → Security Groups
   - Find any instances still in the group
   - Manually terminate them
   - Delete the security group

### Option 3: Cleanup via Web Console

1. **Open ECS Console**: https://ecs.console.aliyun.com/
2. **Navigate to Network → Elastic Network Interface**
3. **Filter by vSwitch ID**
4. **Select and delete** orphaned ENIs (status: "Available")
5. **Go to VPC Console**: https://vpc.console.aliyun.com/
6. **Delete the vSwitch**

## Best Practices for Future Deployments

### 1. Enable Automatic Cleanup

When creating ASK clusters, ensure you have proper deletion protection disabled:

```go
// In your Pulumi code
deleteProtection := false  // Allow deletion without protection
```

### 2. Use Explicit Resource Dependencies

Ensure your Pulumi code has explicit dependencies:

```go
// Ensure cluster is deleted before vSwitch
cluster, err := alicloud.NewCsServerlessKubernetes(ctx, "ragflow-k8s", &alicloud.CsServerlessKubernetesArgs{
    // ... configuration
})

vswitch, err := alicloud.NewVswitch(ctx, "ragflow-vswitch", &alicloud.VswitchArgs{
    // ... configuration
}, pulumi.DependsOn([]pulumi.Resource{cluster}))
```

### 3. Manual Cleanup Workflow

**Always follow this order when destroying stacks:**

1. **Delete workloads first**:
   ```bash
   kubectl delete deployments --all -A
   kubectl delete services --all -A
   ```

2. **Delete the cluster**:
   ```bash
   pulumi destroy -s <stack-name>
   ```

3. **Wait for cloud resources to sync** (5-10 minutes)

4. **Check for orphaned ENIs**:
   ```bash
   aliyun ecs DescribeNetworkInterfaces --RegionId <region>
   ```

5. **Manually delete orphaned ENIs**

6. **Retry pulumi destroy** if it failed initially

## Technical Background

### How ASK/ACK Network Works

1. **Terway CNI Plugin**: ACK uses Terway as the CNI plugin
2. **ENI per Pod**: Each pod gets its own ENI (in ENIIP mode) or shares an ENI (in ENITrunking mode)
3. **Dynamic Creation**: ENIs are created/destroyed as pods are scheduled/terminated
4. **ECI Integration**: In ASK, pods run on Elastic Container Instances (ECI), which create their own ENIs

### Why ENIs Are Left Behind

1. **Race Conditions**: Pods terminating during cluster deletion may leave ENIs
2. **Finalizer Issues**: Kubernetes finalizers may not execute properly
3. **Controller Delays**: The ENI cleanup controller may not process all resources before cluster API is gone
4. **ECI Orphans**: ECI instances may not be properly terminated

## Related Documentation

- [阿里云：删除ACK集群](https://help.aliyun.com/zh/ack/ack-managed-and-ack-dedicated/user-guide/delete-a-cluster-1)
- [阿里云：管理弹性网卡](https://help.aliyun.com/zh/ecs/user-guide/manage-eni)
- [阿里云：删除ACK Serverless集群并选择保留资源](https://help.aliyun.com/zh/ack/serverless-kubernetes/user-guide/delete-a-cluster-2)
- [阿里云：VPC常见问题](https://help.aliyun.com/zh/vpc/frequently-asked-questions)
- [阿里云：产品变更 - ACK自动释放ECI](https://help.aliyun.com/zh/ack/product-overview/product-changes-ack-automatically-releases-elastic-container-instances-when-you-delete-ack-or-ask-clusters)

## FAQ

### Q: Why doesn't Pulumi automatically delete these ENIs?

A: Pulumi only manages resources it creates. ENIs created by Kubernetes (via the Terway CNI plugin) or by ECI are not in Pulumi's state file.

### Q: Can I prevent this from happening?

A: Partially. You can:
- Ensure all pods are deleted before destroying the cluster
- Wait 5-10 minutes after cluster deletion before destroying vSwitches
- Use lifecycle hooks to ensure proper cleanup order

### Q: Do I need to delete the stack completely?

A: No. Once you manually delete the orphaned ENIs, you can run `pulumi destroy` again and it should complete successfully.

### Q: Will I be charged for orphaned ENIs?

A: Yes. ENIs incur costs even when not attached. Clean them up promptly to avoid unnecessary charges.

### Q: How can I find all orphaned ENIs in my account?

A: Use the provided script or run:
```bash
aliyun ecs DescribeNetworkInterfaces --RegionId cn-shanghai --output json | \
  jq '.NetworkInterfaceSets[] | select(.Status == "Available")'
```

## Troubleshooting

### Error: "DependencyViolation.NetworkInterface"

**Cause**: ENIs are still attached to the vSwitch
**Solution**: Run the cleanup script to delete orphaned ENIs

### Error: "DependencyViolation" (Security Group)

**Cause**: ECS instances are still attached to the security group
**Solution**:
1. List instances in the security group
2. Terminate all instances
3. Retry security group deletion

### Error: "The specified resource is being used by other product"

**Cause**: The resource is in use by another Alibaba Cloud service (e.g., SLB, RDS)
**Solution**:
1. Identify which service is using the resource
2. Delete or modify the dependent resource in that service's console
3. Retry deletion

## Conclusion

This vSwitch deletion issue is a **known design limitation**, not a bug. The key is to understand that:

1. **Kubernetes creates resources outside of infrastructure-as-code tools**
2. **Manual cleanup is sometimes necessary**
3. **Proper deletion order is critical**

Use the provided `cleanup_orphaned_eni.sh` script to automate the cleanup process, and follow the best practices to minimize issues in future deployments.

## Additional Resources

- [Pulumi Aliyun Provider Documentation](https://www.pulumi.com/registry/packages/alicloud/api-docs/)
- [Terraform Aliyun Provider Issues](https://github.com/aliyun/terraform-provider-alicloud/issues)
- [Alibaba Cloud ECS Documentation](https://www.alibabacloud.com/help/en/ecs)
- [Alibaba Cloud VPC Documentation](https://www.alibabacloud.com/help/en/vpc)
