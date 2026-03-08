# 孤儿 ENI 清理问题

## 问题描述

有 4 个孤儿 ENI (弹性网卡) 阻止了 VPC 和 VSwitch 的删除：

| ENI ID | 关联 ECI | VSwitch | 状态 |
|--------|----------|---------|------|
| eni-uf67xrc46z8xv7oikwcq | eci-uf6fsznz0dig2c2fkz6y ❌ | vsw-uf6iory0849tnae3fsyeh | InUse |
| eni-uf6b8b9q7t8ro3k6p750 | eci-uf610hwr75541brn5pyh ❌ | vsw-uf68jcej0tsmqtod2gvkp | InUse |
| eni-uf64a34eof7uw0361x7f | eci-uf6h6nl0xq1eq15g7fkx ❌ | vsw-uf68jcej0tsmqtod2gvkp | InUse |
| eni-uf65y6fdxs2bjouacnmg | eci-uf64t4m1qmy2d1u8m8f7 ❌ | vsw-uf68jcej0tsmqtod2gvkp | InUse |

**问题**：ECI 容器已删除，但 ENI 仍显示为 "InUse" 状态且无法删除。这是 Aliyun ECI 的已知问题。

## 已尝试的方法 (全部失败)

❌ 直接删除 ENI - "Primary eni cannot delete"
❌ 分离 ENI - 需要不存在的 InstanceId
❌ 删除 VSwitch - "DependencyViolation.NetworkInterface"
❌ 删除 VPC - "DependencyViolation.VSwitch"
❌ 删除安全组 - "DependencyViolation (instance in security group)"
❌ 修改 ENI 属性 - "InvalidParameter.Conflict"
❌ 创建临时 ECI 容器 - 无法附加到孤儿 ENI

## 解决方案

### 方案1: 通过控制台手动删除 (推荐) ⭐

1. 登录阿里云控制台: https://ecs.console.aliyun.com
2. 进入 "网络和安全" → "弹性网卡"
3. 选择 region: 华东2 (cn-shanghai)
4. 找到这 4 个 ENI，逐个强制删除

**控制台快捷链接**:
- eni-uf67xrc46z8xv7oikwcq: https://ecs.console.aliyun.com/#/network/region/cn-shanghai/eni/eni-uf67xrc46z8xv7oikwcq
- eni-uf6b8b9q7t8ro3k6p750: https://ecs.console.aliyun.com/#/network/region/cn-shanghai/eni/eni-uf6b8b9q7t8ro3k6p750
- eni-uf64a34eof7uw0361x7f: https://ecs.console.aliyun.com/#/network/region/cn-shanghai/eni/eni-uf64a34eof7uw0361x7f
- eni-uf65y6fdxs2bjouacnmg: https://ecs.console.aliyun.com/#/network/region/cn-shanghai/eni/eni-uf65y6fdxs2bjouacnmg

### 方案2: 提交工单

如果控制台也无法删除，提交工单：

**工单路径**: 控制台 → 工单 → 提交工单
- **产品**: 弹性计算 (ECS)
- **问题类型**: 资源管理
- **问题描述**:
  ```
  孤儿 ENI 无法删除，阻止 VPC 清理

  ENI 列表:
  - eni-uf67xrc46z8xv7oikwcq
  - eni-uf6b8b9q7t8ro3k6p750
  - eni-uf64a34eof7uw0361x7f
  - eni-uf65y6fdxs2bjouacnmg

  关联的 ECI 容器已删除，但 ENI 状态仍为 InUse。
  尝试删除 ENI 时提示 "Primary eni cannot delete"。
  请求后台协助强制删除这些孤儿 ENI。

  需要删除的资源:
  - VPC: vpc-uf623yib7wgblxw8bgu4v
  - VSwitch: vsw-uf6iory0849tnae3fsyeh, vsw-uf68jcej0tsmqtod2gvkp
  - SecurityGroup: sg-uf64gawf5mu02hwkgjvj
  ```

### 方案3: 等待自动清理

Aliyun 通常会在 **24-48 小时**内自动清理孤儿资源。

### 方案4: 使用 OpenAPI

尝试使用 Aliyun OpenAPI 直接调用:

```python
import aliyunsdkcore
from aliyunsdkecs.request.v20140526 import DeleteNetworkInterfaceRequest

# 直接调用 API
request = DeleteNetworkInterfaceRequest.DeleteNetworkInterfaceRequest()
request.set_NetworkInterfaceId("eni-uf67xrc46z8xv7oikwcq")
request.set_RegionId("cn-shanghai")
```

## ENI 删除后

ENI 删除后，可以继续删除其他资源:

```bash
# 1. 删除安全组
aliyun ecs DeleteSecurityGroup --RegionId cn-shanghai --SecurityGroupId sg-uf64gawf5mu02hwkgjvj

# 2. 删除 VSwitch
aliyun vpc DeleteVSwitch --RegionId cn-shanghai --VSwitchId vsw-uf6iory0849tnae3fsyeh
aliyun vpc DeleteVSwitch --RegionId cn-shanghai --VSwitchId vsw-uf68jcej0tsmqtod2gvkp

# 3. 删除 VPC
aliyun vpc DeleteVpc --RegionId cn-shanghai --VpcId vpc-uf623yib7wgblxw8bgu4v --force
```

## 已成功清理的资源 ✅

- ✅ Kubernetes 集群 (ACK)
- ✅ RDS 实例
- ✅ ALB/SLB 负载均衡
- ✅ NAT Gateway
- ✅ ECI 容器组 (大部分)

## 已保留的资源 ✅

- ✅ **ACR**: 1 个实例 (infiniflow - RUNNING)
- ✅ **OSS**: 3 个 Bucket
- ✅ **RAM**: 2 个用户 + 57 个角色

## 总结

这是一个 **Aliyun ECI 服务的已知问题**，当 ECI 容器异常终止时，关联的 ENI 可能不会被自动清理。目前没有通过 CLI 解决的方法，**必须通过控制台或提交工单解决**。

相关参考:
- [Aliyun ECI 常见问题](https://help.aliyun.com/document_detail/86495.html)
- [ENI 删除限制](https://help.aliyun.com/document_detail/58495.html)
